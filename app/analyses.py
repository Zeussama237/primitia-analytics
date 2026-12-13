"""Calculs et textes du dashboard, indépendants de Streamlit (donc testables).

Tout ce qui est affiché en texte est produit à partir des données : changer d'entreprise change
les phrases, pas seulement les chiffres.
"""
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src import referentiels  # noqa: E402

JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
MOIS_FR = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre",
           "octobre", "novembre", "décembre"]

# clé : (libellé, nature) ; nature "temps" = ordre chronologique, "ordre" = ordre fixe, "cat" = catégories
DIMENSIONS = {
    "mois": ("Mois", "temps"),
    "trimestre": ("Trimestre", "temps"),
    "jour_semaine": ("Jour de la semaine", "ordre"),
    "region": ("Région du client", "cat"),
    "categorie": ("Catégorie de produit", "cat"),
    "mode_paiement": ("Mode de paiement", "cat"),
}
MESURES = {
    "ca": "Chiffre d'affaires",
    "commandes": "Nombre de commandes",
    "panier": "Panier moyen",
    "clients": "Nombre de clients",
    "delai": "Délai de livraison médian (jours)",
    "note": "Note moyenne",
}
ADDITIVES = {"ca", "commandes"}  # leur somme a un sens : on peut parler de « part du total »
MIN_COMMANDES = 30  # un groupe de moins de 30 commandes n'est pas fiable pour une moyenne ou une médiane


# --------------------------------------------------------------------------- mise en forme

def espace(n, decimales=0):
    return f"{n:,.{decimales}f}".replace(",", " ")


def montant(n, devise=""):
    return f"{espace(n)} {devise}".strip()


def valeur_texte(mesure, v, devise=""):
    if mesure in ("ca", "panier"):
        return montant(v, devise)
    if mesure == "delai":
        return f"{v:.1f} jours"
    if mesure == "note":
        return f"{v:.2f}"
    return espace(v)


def echapper(texte):
    """Protège le signe « $ » (devises « $ » ou « R$ ») : Streamlit le lirait comme une formule."""
    return str(texte).replace("$", "\\$")


def pourcent(x, signe=False):
    return f"{x:+.0%}" if signe else f"{x:.0%}"


# --------------------------------------------------------------------------- préparation

def preparer(cmd):
    """Ajoute les colonnes dérivées (mois, trimestre, jour de la semaine) si elles manquent."""
    cmd = cmd.copy()
    cmd["date_commande"] = pd.to_datetime(cmd["date_commande"])
    if "mois" not in cmd.columns:
        cmd["mois"] = cmd["date_commande"].dt.strftime("%Y-%m")
    cmd["trimestre"] = cmd["date_commande"].dt.to_period("Q").astype(str)
    cmd["jour_semaine"] = cmd["date_commande"].dt.dayofweek.map(dict(enumerate(JOURS)))
    return cmd


def appliquer_noms(cmd, lignes, noms_regions=None, noms_categories=None):
    """Remplace les codes de régions et de catégories par des noms lisibles (copies des tableaux)."""
    cmd = cmd.copy()
    if "region" in cmd.columns:
        cmd["region"] = referentiels.nommer(cmd["region"], "regions", noms_regions)
    if lignes is not None and "categorie" in lignes.columns:
        lignes = lignes.copy()
        lignes["categorie"] = referentiels.nommer(lignes["categorie"], "categories", noms_categories,
                                                  mettre_en_forme=True)
    return cmd, lignes


def libelles_commandes(commandes, lignes, cmd, avec_region=True):
    """Description lisible de chaque commande : « Produit · Région · Date ».

    Le produit est son nom s'il existe, sinon sa catégorie ; le nom du client passe devant s'il existe.
    `commandes` contient au moins id_commande ; `cmd` est le tableau complet des commandes (noms de
    région et de client) ; `lignes` celui des lignes de commande (ou None).
    """
    ids = pd.Series(commandes["id_commande"].values)
    info = cmd.drop_duplicates("id_commande").set_index("id_commande")
    produit = pd.Series(dtype="object")
    if lignes is not None:
        col = next((c for c in ("nom_produit", "categorie") if c in lignes.columns
                    and lignes[c].notna().mean() >= 0.5), None)
        if col:
            l = lignes.dropna(subset=[col])
            l = l[~l[col].astype(str).str.lower().isin(["inconnue", "non classé"])]
            g = l.groupby("id_commande")[col]
            produit = g.first().astype(str) + g.size().map(
                lambda n: "" if n <= 1 else f" + {n - 1} autre{'s' if n > 2 else ''} article"
                                            f"{'s' if n > 2 else ''}")
    morceaux = []
    if "nom_client" in info.columns:
        morceaux.append(ids.map(info["nom_client"]))
    morceaux.append(ids.map(produit))
    if avec_region and "region" in info.columns:
        morceaux.append(ids.map(info["region"]))
    morceaux.append(ids.map(info["date_commande"]).dt.strftime("%d/%m/%Y"))
    df = pd.concat(morceaux, axis=1)
    return list(df.apply(lambda r: " · ".join(str(v) for v in r if pd.notna(v) and str(v) not in ("", "nan")),
                         axis=1))


def commandes_analysees(cmd):
    """Commandes livrées. Si aucune n'est identifiée comme livrée (statuts non regroupés), toutes."""
    if "statut_groupe" in cmd.columns and (cmd["statut_groupe"] == "livree").any():
        return cmd[cmd["statut_groupe"] == "livree"], True
    return cmd, False


def colonne_utile(df, colonne, seuil=0.5):
    return df is not None and colonne in df.columns and df[colonne].notna().mean() >= seuil


def mois_incomplet(cmd):
    """Dernier mois s'il est visiblement incomplet (dernière commande avant le 25 du mois)."""
    dernier = cmd["date_commande"].max()
    return dernier.strftime("%Y-%m") if dernier.day < 25 else None


def mois_de_depart(cmd):
    """Premier mois dont l'activité atteint 10 % de la médiane mensuelle (écarte les mois de lancement)."""
    par_mois = cmd.groupby("mois")["id_commande"].nunique()
    seuil = 0.1 * par_mois.median()
    retenus = par_mois[par_mois >= seuil]
    return retenus.index[0] if len(retenus) else par_mois.index[0]


def dimensions_disponibles(cmd, lignes):
    dims = ["mois", "trimestre", "jour_semaine"]
    if colonne_utile(cmd, "region"):
        dims.append("region")
    if lignes is not None and colonne_utile(lignes, "categorie") \
            and (~lignes["categorie"].astype(str).str.lower().isin(["inconnue", "non classé"])).mean() >= 0.5:
        dims.append("categorie")
    if colonne_utile(cmd, "mode_paiement"):
        dims.append("mode_paiement")
    return dims


def mesures_disponibles(cmd, dimension):
    mesures = ["ca", "commandes", "panier", "clients"]
    if dimension != "categorie":  # délai et note sont des mesures de commande, pas de ligne
        if colonne_utile(cmd, "delai_livraison_j"):
            mesures.append("delai")
        if colonne_utile(cmd, "note_avis"):
            mesures.append("note")
    return mesures


# --------------------------------------------------------------------------- calcul

def calculer(cmd, lignes, dimension, mesure):
    """Valeur de la mesure pour chaque modalité de la dimension.

    Retourne un tableau (modalite, valeur, commandes, part) trié par ordre naturel pour le temps et
    les jours, par valeur décroissante sinon. Les groupes de moins de MIN_COMMANDES commandes sont
    écartés pour les mesures qui ne s'additionnent pas.
    """
    if dimension == "categorie":
        base = lignes.merge(cmd[["id_commande", "id_client"]], on="id_commande")
        g = base.groupby("categorie")
        ca, commandes, clients = g["prix"].sum(), g["id_commande"].nunique(), g["id_client"].nunique()
        extra = {}
    else:
        g = cmd.groupby(dimension)
        ca, commandes, clients = g["montant"].sum(), g["id_commande"].nunique(), g["id_client"].nunique()
        extra = {}
        if "delai_livraison_j" in cmd.columns:
            extra["delai"] = g["delai_livraison_j"].median()
        if "note_avis" in cmd.columns:
            extra["note"] = g["note_avis"].mean()
    series = {"ca": ca, "commandes": commandes, "clients": clients, "panier": ca / commandes, **extra}
    if mesure not in series:
        raise ValueError(f"Mesure indisponible pour cette dimension : {mesure}")
    df = pd.DataFrame({"modalite": ca.index.astype(str), "valeur": series[mesure].values,
                       "commandes": commandes.values}).dropna(subset=["valeur"])
    if mesure not in ADDITIVES:
        df = df[df["commandes"] >= MIN_COMMANDES]
    nature = DIMENSIONS[dimension][1]
    if nature == "temps":
        df = df.sort_values("modalite")
    elif nature == "ordre":
        df = df.assign(_o=df["modalite"].map({j: i for i, j in enumerate(JOURS)})).sort_values("_o") \
            .drop(columns="_o")
    else:
        df = df.sort_values("valeur", ascending=False)
    total = df["valeur"].sum()
    df["part"] = df["valeur"] / total if mesure in ADDITIVES and total else float("nan")
    return df.reset_index(drop=True)


# --------------------------------------------------------------------------- textes

def texte_repartition(df, dimension, mesure, devise=""):
    """Phrases qui décrivent le tableau calculé : tête de classement, concentration, évolution."""
    if df.empty:
        return ["Pas assez de données pour cette combinaison (groupes de moins de "
                f"{MIN_COMMANDES} commandes écartés)."]
    lib_dim, nature = DIMENSIONS[dimension][0].lower(), DIMENSIONS[dimension][1]
    lib_mes = MESURES[mesure].lower()
    fmt = lambda v: valeur_texte(mesure, v, devise)  # noqa: E731
    phrases = []

    if nature == "temps" and len(df) >= 2:
        premier, dernier = df.iloc[0], df.iloc[-1]
        phrase = f"Entre {premier['modalite']} et {dernier['modalite']}, le {lib_mes} passe de " \
                 f"{fmt(premier['valeur'])} à {fmt(dernier['valeur'])}"
        if premier["valeur"] > 0:
            phrase += f" ({pourcent(dernier['valeur'] / premier['valeur'] - 1, True)})"
        phrases.append(phrase + ".")
        haut, bas = df.loc[df["valeur"].idxmax()], df.loc[df["valeur"].idxmin()]
        phrases.append(f"Point haut : {haut['modalite']} ({fmt(haut['valeur'])}). "
                       f"Point bas : {bas['modalite']} ({fmt(bas['valeur'])}).")
    elif nature == "ordre" and len(df) >= 2:
        haut, bas = df.loc[df["valeur"].idxmax()], df.loc[df["valeur"].idxmin()]
        phrases.append(f"Le {lib_mes} est le plus élevé le {haut['modalite']} ({fmt(haut['valeur'])}) "
                       f"et le plus faible le {bas['modalite']} ({fmt(bas['valeur'])}).")
    elif mesure in ADDITIVES:
        t = df.iloc[0]
        phrases.append(f"« {t['modalite']} » arrive en tête ({lib_dim}) avec {fmt(t['valeur'])}, "
                       f"soit {pourcent(t['part'])} du total.")
        if len(df) >= 4:
            part3 = df["part"].head(3).sum()
            phrases.append(f"Les 3 premiers cumulent {pourcent(part3)} du total, "
                           f"les {len(df) - 3} autres {pourcent(1 - part3)}.")
        if t["part"] >= 0.5:
            phrases.append("Forte concentration : plus de la moitié dépend d'une seule modalité.")
    elif len(df) >= 2:
        haut, bas = df.iloc[0], df.iloc[-1]
        phrases.append(f"Valeur la plus élevée : « {haut['modalite']} » ({fmt(haut['valeur'])}). "
                       f"La plus faible : « {bas['modalite']} » ({fmt(bas['valeur'])}).")
        if bas["valeur"] > 0:
            ecart = haut["valeur"] / bas["valeur"]
            phrases.append(f"Écart entre les deux : ×{ecart:.1f}." if ecart >= 1.1 else
                           "Les valeurs sont très proches : pas de différence marquée entre les modalités.")
    else:
        phrases.append(f"Une seule modalité : « {df.iloc[0]['modalite']} » ({fmt(df.iloc[0]['valeur'])}).")
    return phrases


def faits_marquants(cmd, devise=""):
    """Quelques phrases de synthèse pour la vue d'ensemble, calculées sur les commandes données."""
    n_cmd, n_cli = cmd["id_commande"].nunique(), cmd["id_client"].nunique()
    debut, fin = cmd["date_commande"].min(), cmd["date_commande"].max()
    phrases = [f"Du {debut:%d/%m/%Y} au {fin:%d/%m/%Y} : {espace(n_cmd)} commandes passées par "
               f"{espace(n_cli)} clients, pour un chiffre d'affaires de {montant(cmd['montant'].sum(), devise)}."]

    ca_mois = cmd.groupby("mois")["montant"].sum()
    inc = mois_incomplet(cmd)
    if inc in ca_mois.index:
        ca_mois = ca_mois.drop(inc)
    for n in (12, 6, 3):
        if len(ca_mois) >= 2 * n:
            recent, avant = ca_mois.iloc[-n:].sum(), ca_mois.iloc[-2 * n:-n].sum()
            if avant > 0:
                evo = recent / avant - 1
                sens = "en hausse" if evo > 0.02 else "en baisse" if evo < -0.02 else "stable"
                phrases.append(f"Sur les {n} derniers mois complets, le chiffre d'affaires est de "
                               f"{montant(recent, devise)}, {sens} ({pourcent(evo, True)}) par rapport "
                               f"aux {n} mois précédents.")
            break

    par_client = cmd.groupby("id_client")["id_commande"].nunique()
    part_rec = float((par_client > 1).mean())
    lecture = ("la fidélisation est le principal levier de croissance" if part_rec < 0.10
               else "une base de clients fidèles existe" if part_rec >= 0.40
               else "une part significative de clients revient")
    phrases.append(f"{pourcent(part_rec)} des clients ont commandé plus d'une fois : {lecture}.")

    med, moy = cmd["montant"].median(), cmd["montant"].mean()
    phrase = f"Le panier médian est de {montant(med, devise)}"
    if med > 0 and moy > 1.3 * med:
        phrase += f" ; quelques gros paniers tirent la moyenne à {montant(moy, devise)}"
    phrases.append(phrase + ".")

    if cmd["mois"].nunique() >= 12:
        saison = cmd.assign(m=cmd["date_commande"].dt.month).groupby(["m", "mois"])["montant"].sum() \
            .groupby("m").mean()
        phrases.append(f"En moyenne, le mois le plus fort de l'année est {MOIS_FR[saison.idxmax() - 1]} "
                       f"et le plus faible {MOIS_FR[saison.idxmin() - 1]}.")
    return phrases


def faits_livraison(cmd):
    """Phrases sur les délais et les retards."""
    c = cmd.dropna(subset=["delai_livraison_j"])
    phrases = [f"Délai de livraison médian : {c['delai_livraison_j'].median():.0f} jours "
               f"(9 commandes sur 10 sont livrées en moins de {c['delai_livraison_j'].quantile(0.9):.0f} jours)."]
    if colonne_utile(c, "retard_j"):
        r = c.dropna(subset=["retard_j"])
        part = float((r["retard_j"] > 0).mean())
        phrases.append(f"{pourcent(part)} des commandes arrivent après la date promise.")
        if colonne_utile(r, "note_avis"):
            a = r.dropna(subset=["note_avis"])
            en_retard, ok = a[a["retard_j"] > 0]["note_avis"], a[a["retard_j"] <= 0]["note_avis"]
            if len(en_retard) >= MIN_COMMANDES and len(ok) >= MIN_COMMANDES:
                phrases.append(f"Note moyenne : {en_retard.mean():.2f} pour les commandes en retard, "
                               f"contre {ok.mean():.2f} pour les autres.")
    return phrases


def faits_satisfaction(cmd):
    """Phrases sur les notes d'avis."""
    a = cmd.dropna(subset=["note_avis"])
    insatisfait = float((a["note_avis"] <= 2).mean())
    phrases = [f"Note moyenne : {a['note_avis'].mean():.2f} sur {len(a)} commandes notées ; "
               f"{pourcent(insatisfait)} des notes sont de 2 ou moins."]
    if colonne_utile(a, "region"):
        r = a.groupby("region")["note_avis"].agg(["mean", "count"])
        r = r[r["count"] >= MIN_COMMANDES].sort_values("mean")
        if len(r) >= 2:
            phrases.append(f"Région la moins bien notée : {r.index[0]} ({r['mean'].iloc[0]:.2f}) ; "
                           f"la mieux notée : {r.index[-1]} ({r['mean'].iloc[-1]:.2f}).")
    return phrases


# --------------------------------------------------------------------------- textes de prévision

def textes_previsions(res, serie, horizon, devise="", ajustement=0.0):
    """Phrases de lecture d'une prévision (voir src/prevision.py)."""
    prev = res["prevision"]
    coef = 1 + ajustement
    total, bas, haut = prev["valeur"].sum() * coef, prev["bas"].sum() * coef, prev["haut"].sum() * coef
    recent = serie.iloc[-horizon:].sum()
    phrases = []
    evo = f", soit {pourcent(total / recent - 1, True)} par rapport aux {horizon} derniers mois " \
          f"({montant(recent, devise)})" if recent > 0 else ""
    phrases.append(f"Sur les {horizon} prochains mois ({prev['mois'].iloc[0]} à {prev['mois'].iloc[-1]}), "
                   f"le chiffre d'affaires attendu est d'environ {montant(total, devise)}{evo}.")
    phrases.append(f"Fourchette indicative (environ 4 chances sur 5) : entre {montant(bas, devise)} "
                   f"et {montant(haut, devise)}.")
    haut_m, bas_m = prev.loc[prev["valeur"].idxmax()], prev.loc[prev["valeur"].idxmin()]
    if len(prev) > 1 and haut_m["mois"] != bas_m["mois"]:
        phrases.append(f"Mois le plus fort attendu : {haut_m['mois']} ({montant(haut_m['valeur'] * coef, devise)}) ; "
                       f"le plus faible : {bas_m['mois']} ({montant(bas_m['valeur'] * coef, devise)}).")
    ref = res["comparaison"]
    phrase = f"Méthode retenue : {res['methode'].lower()}. Sur les derniers mois connus, elle se trompe en " \
             f"moyenne de {res['erreur']:.0%} (fiabilité {res['qualite']})"
    autre = ref[ref["methode"] == "Moyenne des 3 derniers mois"]
    if res["methode"] != "Moyenne des 3 derniers mois" and not autre.empty:
        phrase += f", contre {autre['erreur'].iloc[0]:.0%} pour la simple moyenne des 3 derniers mois"
    phrases.append(phrase + ".")
    if ajustement:
        phrases.append(f"Hypothèse appliquée : {pourcent(ajustement, True)} sur les ventes prévues.")
    phrases += res["avertissements"]
    return phrases


def textes_categories(tab, marche, horizon, devise=""):
    """Phrases de lecture des perspectives par catégorie."""
    phrases = [f"Croissance attendue de l'ensemble sur {horizon} mois : {pourcent(marche, True)}. "
               "Une catégorie est dite porteuse si elle devrait croître d'au moins 20 points de plus."]
    porteuses = tab[tab["perspective"] == "porteuse"].head(3)
    if not porteuses.empty:
        liste = ", ".join(f"{r['categorie']} ({pourcent(r['croissance'], True)})" for _, r in porteuses.iterrows())
        phrases.append(f"Catégories porteuses : {liste}.")
    else:
        phrases.append("Aucune catégorie ne se démarque nettement de l'ensemble.")
    reculs = tab[tab["perspective"] == "en recul"].tail(3)
    if not reculs.empty:
        liste = ", ".join(f"{r['categorie']} ({pourcent(r['croissance'], True)})" for _, r in reculs.iterrows())
        phrases.append(f"Catégories en recul relatif : {liste}.")
    gros = tab.sort_values("gain", ascending=False).iloc[0]
    if gros["gain"] > 0:
        phrases.append(f"Plus gros gain attendu en valeur : {gros['categorie']} "
                       f"(+{montant(gros['gain'], devise)} sur la période).")
    return phrases


# --------------------------------------------------------------------------- produits et catégories

JOURS_PRODUIT_RECENT = 90  # un produit mis en vente depuis moins de 90 jours n'est pas jugé « peu vendu »
MESURES_PRODUIT = {"ca": "Chiffre d'affaires", "quantite": "Quantités vendues"}


def produits_disponibles(lignes):
    """La page Produits et catégories a besoin des lignes de commande et d'un produit ou d'une catégorie."""
    if lignes is None:
        return False
    return colonne_utile(lignes, "id_produit") or colonne_utile(lignes, "nom_produit") \
        or "categorie" in dimensions_disponibles(None, lignes)


def preparer_produits(lignes, cmd):
    """Lignes des commandes de `cmd`, avec date, mois, quantité, clé et libellé de produit.

    - quantite : unités vendues sur la ligne (1 si l'entreprise n'a pas de quantité : une ligne = un article) ;
    - _cle : identifiant du produit (à défaut son nom), None si les données n'ont aucun des deux ;
    - produit : nom lisible (nom le plus fréquent du produit, sinon « Produit » + début du code).
    """
    l = lignes.merge(cmd[["id_commande", "date_commande", "mois"]], on="id_commande")
    l["quantite"] = pd.to_numeric(l["quantite"], errors="coerce").fillna(1.0) if "quantite" in l.columns else 1.0
    if colonne_utile(l, "id_produit"):
        l["_cle"] = l["id_produit"].astype("string")
    elif colonne_utile(l, "nom_produit"):
        l["_cle"] = l["nom_produit"].astype("string")
    else:
        l["_cle"] = pd.Series([None] * len(l), index=l.index, dtype="string")
        l["produit"] = None
        return l
    noms = {}
    if colonne_utile(l, "nom_produit"):
        paires = (l.dropna(subset=["_cle", "nom_produit"]).groupby(["_cle", "nom_produit"]).size()
                  .reset_index(name="n").sort_values("n", ascending=False).drop_duplicates("_cle"))
        noms = dict(zip(paires["_cle"], paires["nom_produit"].astype(str)))
    cles = l["_cle"].dropna().unique()
    libelles = {k: noms.get(k) or f"Produit {str(k)[:8]}" for k in cles}
    l["produit"] = l["_cle"].map(libelles)
    return l


def filtrer_categories(l, categories):
    if categories and "categorie" in l.columns:
        return l[l["categorie"].isin(categories)]
    return l


def resume_produits(l):
    """Un produit par ligne : chiffre d'affaires, quantités, commandes, première vente."""
    l = l.dropna(subset=["_cle"])
    if l.empty:
        return pd.DataFrame(columns=["_cle", "produit", "categorie", "ca", "quantite", "commandes",
                                     "premiere_vente"])
    agg = {"produit": ("produit", "first"), "ca": ("prix", "sum"), "quantite": ("quantite", "sum"),
           "commandes": ("id_commande", "nunique"), "premiere_vente": ("date_commande", "min")}
    if "categorie" in l.columns:
        agg["categorie"] = ("categorie", "first")
    df = l.groupby("_cle").agg(**agg)
    if "categorie" not in df.columns:
        df["categorie"] = None
    return df.reset_index()


def premieres_ventes(l):
    """Date de la première vente de chaque produit, sur tout l'historique : {clé: date}."""
    return l.dropna(subset=["_cle"]).groupby("_cle")["date_commande"].min()


def classer_produits(resume, mesure="ca", nombre=10, plus_vendus=True, date_fin=None, exclure_recents=True):
    """Palmarès des produits. Pour les moins vendus, les produits trop récents sont écartés si demandé
    (ils n'ont pas eu le temps de se vendre) : `resume` doit alors contenir `premiere_vente`."""
    df = resume
    if not plus_vendus and exclure_recents and date_fin is not None and "premiere_vente" in df.columns:
        limite = pd.Timestamp(date_fin) - pd.Timedelta(days=JOURS_PRODUIT_RECENT)
        df = df[df["premiere_vente"] <= limite]
    df = df.sort_values([mesure, "produit"], ascending=[not plus_vendus, True])
    return df.head(nombre).reset_index(drop=True)


def par_categorie(l):
    """Chiffre d'affaires, quantités, commandes et nombre de produits par catégorie."""
    if "categorie" not in l.columns:
        return pd.DataFrame()
    g = l.dropna(subset=["categorie"]).groupby("categorie")
    df = pd.DataFrame({"ca": g["prix"].sum(), "quantite": g["quantite"].sum(),
                       "commandes": g["id_commande"].nunique(), "produits": g["_cle"].nunique()})
    df["part_ca"] = df["ca"] / df["ca"].sum() if df["ca"].sum() else float("nan")
    return df.sort_values("ca", ascending=False).rename_axis("categorie").reset_index()


def evolution_mensuelle(l, mesure="ca"):
    colonne = "prix" if mesure == "ca" else "quantite"
    return l.groupby("mois")[colonne].sum().reset_index().rename(columns={colonne: "valeur"})


def texte_produits(l, total_ca, categories, resume, devise="", nombre=10, date_fin=None):
    """Phrases décrivant la sélection (catégories choisies) : poids, produits phares et peu vendus."""
    phrases = []
    ca, unites = float(l["prix"].sum()), float(l["quantite"].sum())
    portee, verbe = (f"Les catégories choisies ({', '.join(categories)})", "représentent") if categories \
        else ("L'ensemble des ventes", "représente")
    p = f"{portee} {verbe} {montant(ca, devise)} de chiffre d'affaires et {espace(unites)} unités vendues"
    if categories and total_ca:
        p += f", soit {pourcent(ca / total_ca)} du chiffre d'affaires total"
    if len(resume):
        p += f", sur {espace(len(resume))} produits"
    phrases.append(p + ".")
    if resume.empty:
        return phrases
    top_ca = classer_produits(resume, "ca", 1).iloc[0]
    top_q = classer_produits(resume, "quantite", 1).iloc[0]
    phrases.append(f"Le produit qui rapporte le plus est « {top_ca['produit']} » "
                   f"({montant(top_ca['ca'], devise)}, {espace(top_ca['quantite'])} unités).")
    if top_q["produit"] != top_ca["produit"]:
        phrases.append(f"Le plus vendu en quantités est « {top_q['produit']} » "
                       f"({espace(top_q['quantite'])} unités, {montant(top_q['ca'], devise)}).")
    bas = classer_produits(resume, "ca", 1, plus_vendus=False, date_fin=date_fin)
    if len(bas):
        b = bas.iloc[0]
        phrases.append(f"Le produit qui rapporte le moins, parmi ceux en vente depuis plus de "
                       f"{JOURS_PRODUIT_RECENT} jours, est « {b['produit']} » "
                       f"({montant(b['ca'], devise)}, {espace(b['quantite'])} unités).")
    if len(resume) >= 20 and ca:
        part = resume.nlargest(nombre, "ca")["ca"].sum() / resume["ca"].sum()
        phrases.append(f"Les {nombre} premiers produits réalisent {pourcent(part)} du chiffre d'affaires "
                       f"de la sélection.")
    return phrases
