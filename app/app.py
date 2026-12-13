import json
import sys
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st
import yaml
from sqlalchemy import create_engine, inspect

st.set_page_config(page_title="Primitia, tableau de bord", layout="wide")

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE))  # pour importer le dossier src
import analyses as an  # noqa: E402
from page_configuration import page_configuration  # noqa: E402
import connexion  # noqa: E402
import page_comptes  # noqa: E402
import page_synchronisation  # noqa: E402
import page_previsions  # noqa: E402
import page_produits  # noqa: E402
import theme  # noqa: E402
from src import marque, referentiels  # noqa: E402

# Porte d'entrée : sans compte connecté, seule la page de connexion est affichée.
UTILISATEUR = st.session_state.get("utilisateur")
if UTILISATEUR is None:
    connexion.page_connexion()
    st.stop()
EST_DEV = UTILISATEUR["role"] == "developpeur"


# --------------------------------------------------------------------------- entreprises et données

def lister_entreprises():
    """Entreprises disponibles : une base pivot par entreprise.

    La base d'Olist du prototype (data/processed) contient en plus les segments, les scores et les
    tendances produits par les notebooks : elle est utilisée pour « olist » quand elle existe.
    """
    res = {d.parent.name: d for d in sorted((RACINE / "data" / "entreprises").glob("*/pivot.db"))}
    ancienne = RACINE / "data" / "processed" / "pivot.db"
    if ancienne.exists():
        res["olist"] = ancienne
    return res


@st.cache_resource
def get_engine(db):
    return create_engine(f"sqlite:///{Path(db).as_posix()}")


@st.cache_data
def _charger(requete, db):
    return pd.read_sql(requete, get_engine(db))


@st.cache_data
def _tables(db):
    return inspect(get_engine(db)).get_table_names()


@st.cache_data
def _donnees(db, noms_regions="null", noms_categories="null"):
    """Commandes (et lignes de commande si elles existent) d'une entreprise, avec des noms lisibles
    pour les régions et les catégories (référentiel connu ou noms personnalisés de l'entreprise)."""
    cmd = pd.read_sql("SELECT * FROM commandes", get_engine(db), parse_dates=["date_commande"])
    lignes = pd.read_sql("SELECT * FROM lignes_commande", get_engine(db)) \
        if "lignes_commande" in _tables(db) else None
    cmd, lignes = an.appliquer_noms(an.preparer(cmd), lignes, json.loads(noms_regions),
                                    json.loads(noms_categories))
    return cmd, lignes


def bloc_utilisateur():
    """Compte connecté et bouton de déconnexion, en bas de la barre latérale."""
    st.sidebar.divider()
    st.sidebar.markdown(f"**{UTILISATEUR['nom_affiche']}**  \n"
                        + ("Mode développeur" if EST_DEV else "Espace entreprise"))
    if st.sidebar.button("Se déconnecter"):
        connexion.deconnecter()


ENTREPRISES = lister_entreprises()
if EST_DEV:
    # Le développeur choisit l'entreprise qu'il regarde.
    NOM = st.sidebar.selectbox("Entreprise", list(ENTREPRISES),
                               index=list(ENTREPRISES).index("olist") if "olist" in ENTREPRISES else 0) \
        if ENTREPRISES else None
else:
    # Une entreprise ne voit QUE la sienne : le nom vient du compte, jamais d'un choix à l'écran.
    NOM = UTILISATEUR["entreprise"]
    if NOM not in ENTREPRISES:
        theme.appliquer(marque.COULEUR_DEFAUT, masquer_barre=True)
        theme.entete(marque.charger_marque(NOM or "entreprise"))
        st.info("Vos données ne sont pas encore disponibles. Contactez votre interlocuteur Primitia.")
        bloc_utilisateur()
        st.stop()
DB = ENTREPRISES.get(NOM)
TABLES = _tables(str(DB)) if DB else []
MARQUE = marque.charger_marque(NOM) if NOM else {"nom_affiche": "Primitia", "couleur": marque.COULEUR_DEFAUT,
                                                 "logo": None, "devise": ""}
DEVISE = MARQUE["devise"]
theme.appliquer(MARQUE["couleur"], masquer_barre=not EST_DEV)


def charger(requete):
    """Requête SQL sur la base de l'entreprise sélectionnée (utilisée par les pages d'analyses avancées)."""
    return _charger(requete, str(DB))


def espace(n):
    return an.espace(n)


# --------------------------------------------------------------------------- pages générales
# Elles lisent uniquement les tables génériques du schéma pivot : elles marchent pour toute entreprise.

def phrases(liste):
    for p in liste:
        st.markdown(f"- {an.echapper(p)}")


def _complet(n, devise=""):
    """Nombre en entier, avec des espaces insécables entre les milliers : il ne se coupe jamais au milieu
    (seul le retour à la ligne avant la devise est possible)."""
    return f"{an.espace(n).replace(' ', chr(160))} {devise}".strip()


def vue_ensemble(c, devise):
    st.title("Vue d'ensemble")
    par_client = c.groupby("id_client")["id_commande"].nunique()
    k1, k2, k3, k4, k5 = st.columns([1.7, 1, 1, 1.2, 1.2])
    k1.metric("Chiffre d'affaires", _complet(c["montant"].sum(), devise))
    k2.metric("Commandes", _complet(c["id_commande"].nunique()))
    k3.metric("Clients", _complet(c["id_client"].nunique()))
    k4.metric("Panier médian", _complet(c["montant"].median(), devise))
    k5.metric("Clients récurrents", f"{(par_client > 1).mean():.1%}")

    m = c.groupby("mois").agg(ca=("montant", "sum")).reset_index()
    st.plotly_chart(px.bar(m, x="mois", y="ca", title="Chiffre d'affaires par mois",
                           labels={"ca": f"CA ({devise})" if devise else "CA", "mois": "Mois"}))
    inc = an.mois_incomplet(c)
    if inc:
        st.caption(f"Le mois {inc} semble incomplet (dernière commande avant le 25) : "
                   "sa baisse apparente peut être trompeuse.")


def page_explorer(c, lignes, devise):
    st.title("Explorer les données")
    dims = an.dimensions_disponibles(c, lignes)
    a, b, d = st.columns(3)
    dimension = a.selectbox("Répartir selon", dims, format_func=lambda k: an.DIMENSIONS[k][0])
    mesures = an.mesures_disponibles(c, dimension)
    mesure = b.selectbox("Mesure", mesures, format_func=lambda k: an.MESURES[k])
    nature = an.DIMENSIONS[dimension][1]
    formes = ["Barres", "Barres horizontales", "Camembert", "Treemap", "Tableau seul"]
    if nature in ("temps", "ordre"):
        formes.insert(1, "Courbe")
    forme = d.selectbox("Représentation", formes)

    cmd = c
    if nature == "temps":
        inc = an.mois_incomplet(c)
        if inc and st.checkbox(f"Exclure le mois {inc}, qui semble incomplet", value=True):
            cmd = c[c["mois"] != inc]
    df = an.calculer(cmd, lignes, dimension, mesure)
    if nature == "cat" and len(df) > 5:
        top = st.slider("Nombre de modalités affichées", 5, min(30, len(df)), min(10, len(df)))
        df = df.head(top)
    st.subheader(f"{an.MESURES[mesure]} par {an.DIMENSIONS[dimension][0].lower()}")
    phrases(an.texte_repartition(df, dimension, mesure, devise))
    if df.empty:
        return

    etiquettes = {"modalite": an.DIMENSIONS[dimension][0], "valeur": an.MESURES[mesure]}
    if forme == "Barres":
        g = px.bar(df, x="modalite", y="valeur", labels=etiquettes)
    elif forme == "Barres horizontales":
        g = px.bar(df, x="valeur", y="modalite", orientation="h", labels=etiquettes)
        g.update_layout(yaxis={"categoryorder": "total ascending"}, height=max(350, 28 * len(df)))
    elif forme == "Courbe":
        g = px.line(df, x="modalite", y="valeur", markers=True, labels=etiquettes)
    elif forme == "Camembert":
        g = px.pie(df, names="modalite", values="valeur")
    elif forme == "Treemap":
        g = px.treemap(df, path=["modalite"], values="valeur")
    else:
        g = None
    if g is not None:
        st.plotly_chart(g)
    if mesure not in an.ADDITIVES and nature == "cat":
        st.caption(f"Les groupes de moins de {an.MIN_COMMANDES} commandes sont écartés : "
                   "une moyenne ou une médiane y serait peu fiable.")
    if forme in ("Camembert", "Treemap") and mesure not in an.ADDITIVES:
        st.caption("Ce type de graphique a surtout du sens pour une mesure qui s'additionne "
                   "(chiffre d'affaires, nombre de commandes).")

    tab = df.rename(columns={"modalite": an.DIMENSIONS[dimension][0], "valeur": an.MESURES[mesure],
                             "commandes": "Commandes", "part": "Part du total"})
    if mesure not in an.ADDITIVES:
        tab = tab.drop(columns="Part du total")
    else:
        tab["Part du total"] = tab["Part du total"].map(lambda v: f"{v:.1%}")
    st.dataframe(tab, hide_index=True)
    st.download_button("Télécharger le tableau (CSV)", tab.to_csv(index=False).encode("utf-8"),
                       "tableau.csv", "text/csv")


def page_livraisons(c):
    st.title("Livraisons")
    phrases(an.faits_livraison(c))
    d = c.dropna(subset=["delai_livraison_j"])
    st.plotly_chart(px.histogram(d[d["delai_livraison_j"] <= d["delai_livraison_j"].quantile(0.99)],
                                 x="delai_livraison_j", nbins=40,
                                 labels={"delai_livraison_j": "Délai de livraison (jours)"},
                                 title="Distribution des délais (99 % des commandes)"))
    if an.colonne_utile(d, "region"):
        r = d.groupby("region").agg(delai=("delai_livraison_j", "median"),
                                    commandes=("id_commande", "nunique"))
        r = r[r["commandes"] >= an.MIN_COMMANDES].sort_values("delai", ascending=False).head(15)
        st.plotly_chart(px.bar(r.reset_index(), x="delai", y="region", orientation="h",
                               labels={"delai": "Délai médian (jours)", "region": ""},
                               title="Délai médian par région (les plus lentes)"))


def page_satisfaction(c):
    st.title("Satisfaction client")
    phrases(an.faits_satisfaction(c))
    a = c.dropna(subset=["note_avis"])
    rep = a["note_avis"].round().value_counts(normalize=True).sort_index().reset_index()
    rep.columns = ["note", "part"]
    st.plotly_chart(px.bar(rep, x="note", y="part", text_auto=".0%", title="Répartition des notes",
                           labels={"note": "Note", "part": "Part des commandes"}))
    m = a.groupby("mois").agg(note=("note_avis", "mean"), n=("id_commande", "nunique")).reset_index()
    m = m[m["n"] >= an.MIN_COMMANDES]
    st.plotly_chart(px.line(m, x="mois", y="note", markers=True, title="Note moyenne par mois",
                            labels={"note": "Note moyenne", "mois": "Mois"}))


# --------------------------------------------------------------------------- pages d'analyses avancées
# Elles reposent sur des tables produites par les notebooks (segments, scores, tendances). Elles ne
# sont proposées que si ces tables existent pour l'entreprise choisie.

LIBELLES = {"clients": "Clients", "part_clients": "Part des clients",
            "recence_j": "Récence médiane (jours)", "montant_median": "Montant médian (R$)",
            "echeances": "Échéances médianes", "part_carte": "Part payant par carte",
            "delai_j": "Délai médian (jours)", "retard_j": "Retard médian (jours)",
            "note": "Note moyenne", "part_recurrents": "Part de clients récurrents"}

DESC_A = {
    "Acheteurs actifs à panier élevé": "Achat récent, panier médian d'environ 139 R$, payé en plusieurs fois par carte.",
    "Payeurs hors carte": "Paient sans carte de crédit (bordereau, bon d'achat, débit), panier d'environ 74 R$.",
    "Clients dormants": "Dernier achat il y a plus d'un an, panier d'environ 70 R$.",
    "Petits paniers au comptant": "Achat récent, petit panier (environ 40 R$), carte, paiement comptant.",
    "Gros achats à crédit": "Panier d'environ 200 R$, payé en 8 fois par carte.",
}
DESC_B = {
    "Bien livrés, très satisfaits": "Livraison rapide (7 jours), en avance sur la date promise, note de 4,8.",
    "Livraison longue, promesse tenue": "Livraison d'environ 17 jours mais avant la date promise, note de 4,5.",
    "Insatisfaits sans retard": "Livraison normale, sans retard, mais note d'environ 2 : la cause est ailleurs.",
    "Gros retard": "Livraison d'environ 33 jours, en retard, note d'environ 1,6.",
}


def afficher_segments(profil, descriptions, colonnes):
    profil = profil.sort_values("clients", ascending=False)
    g = px.bar(profil, x="part_clients", y="segment", orientation="h", text_auto=".0%",
               labels={"part_clients": "Part des clients", "segment": ""})
    g.update_layout(yaxis={"categoryorder": "total ascending"})
    st.plotly_chart(g)
    for _, r in profil.iterrows():
        st.markdown(f"**{r['segment']}** ({r['part_clients']:.0%} des clients) : "
                    f"{descriptions.get(r['segment'], '')}")
    tab = profil[["segment"] + colonnes].copy()
    for c in ("part_clients", "part_carte", "part_recurrents"):
        if c in tab.columns:
            tab[c] = tab[c].map(lambda v: f"{v:.1%}")
    st.dataframe(tab.rename(columns={"segment": "Segment", **LIBELLES}), hide_index=True)


def page_segments():
    st.title("Segments clients")
    st.write("Deux regards complémentaires : comment le client achète, et comment sa commande "
             "s'est passée.")
    t_a, t_b, t_c = st.tabs(["Comportement d'achat", "Expérience de livraison", "Croisement"])

    with t_a:
        afficher_segments(charger("SELECT * FROM profil_segments_achat"), DESC_A,
                          ["clients", "part_clients", "recence_j", "montant_median", "echeances",
                           "part_carte", "note", "part_recurrents"])
    with t_b:
        afficher_segments(charger("SELECT * FROM profil_segments_experience"), DESC_B,
                          ["clients", "part_clients", "delai_j", "retard_j", "note"])
    with t_c:
        cr = charger("""SELECT segment_achat, segment_experience, COUNT(*) AS n
                        FROM segments_clients
                        WHERE segment_achat IS NOT NULL AND segment_experience IS NOT NULL
                        GROUP BY 1, 2""")
        m = cr.pivot(index="segment_achat", columns="segment_experience", values="n").fillna(0)
        m = m.div(m.sum(axis=1), axis=0)
        st.plotly_chart(px.imshow(m, text_auto=".0%", aspect="auto",
                                  labels={"x": "Expérience de livraison",
                                          "y": "Comportement d'achat", "color": "Part"}))
        st.caption("Lecture : chaque ligne montre comment les clients d'un segment d'achat se "
                   "répartissent entre les segments d'expérience. Les lignes sont presque "
                   "identiques : savoir comment un client achète ne dit rien de la façon dont "
                   "sa commande se passe (indice d'accord de 0,001).")
def page_risque():
    st.title("Risque d'insatisfaction")
    st.write("Un client est considéré comme insatisfait s'il note sa commande 2 sur 5 ou moins. "
             "Le modèle classe les commandes par niveau de risque : ce n'est pas une probabilité.")

    sc = charger("""SELECT s.id_commande, s.date_commande, s.risque_commande,
                           s.risque_apres_livraison, s.score_commande, s.score_apres_livraison,
                           s.insatisfait_reel, s.jeu,
                           c.montant, c.nb_articles, c.region, c.retard_j
                    FROM scores_commandes s JOIN commandes c USING (id_commande)""")

    choix = st.radio("Moment de la prédiction", ["À la commande", "Après livraison"],
                     horizontal=True)
    apres = choix == "Après livraison"
    col_risque = "risque_apres_livraison" if apres else "risque_commande"
    col_score = "score_apres_livraison" if apres else "score_commande"

    te = sc[(sc["jeu"] == "test") & sc[col_risque].notna()]
    taux = (te.groupby(col_risque)["insatisfait_reel"].agg(["mean", "count"])
            .reindex(["faible", "moyen", "élevé"]).reset_index())
    taux.columns = ["niveau", "taux", "commandes"]
    moyenne = te["insatisfait_reel"].mean()
    taux_eleve = taux.loc[taux["niveau"] == "élevé", "taux"].iloc[0]

    k1, k2, k3 = st.columns(3)
    k1.metric("Insatisfaction moyenne (test)", f"{moyenne:.1%}")
    k2.metric("Niveau de risque élevé", f"{taux_eleve:.1%}")
    k3.metric("Écart avec la moyenne", f"×{taux_eleve / moyenne:.1f}")

    g = px.bar(taux, x="niveau", y="taux", text_auto=".0%",
               title="Taux d'insatisfaction observé selon le niveau de risque",
               labels={"niveau": "Niveau de risque", "taux": "Insatisfaits"})
    g.add_hline(y=moyenne, line_dash="dash", annotation_text="Moyenne")
    st.plotly_chart(g)
    st.caption("Mesuré sur les commandes les plus récentes, qui n'ont pas servi à entraîner le "
               "modèle. Qualité du classement (AUC) : 0,59 à la commande, 0,69 après livraison.")

    st.subheader("Commandes à surveiller en priorité")
    colonnes = ["id_commande", "date_commande", "montant", "nb_articles"]
    if apres:
        colonnes.append("retard_j")
    colonnes.append(col_score)
    haut = (te[te[col_risque] == "élevé"].sort_values(col_score, ascending=False)[colonnes]
            .assign(date_commande=lambda x: x["date_commande"].astype(str).str[:10]))
    # Les identifiants de commande sont illisibles : on décrit chaque commande (produit, région, date).
    haut.insert(0, "commande", an.libelles_commandes(haut, lignes_all, cmd_all, avec_region=False))
    haut["region"] = haut["id_commande"].map(cmd_all.drop_duplicates("id_commande")
                                             .set_index("id_commande")["region"])
    noms = {"commande": "Commande", "date_commande": "Date", "montant": "Montant", "nb_articles": "Articles",
            "region": "Région", "retard_j": "Retard (jours)", col_score: "Score de risque"}
    ordre = ["commande", "montant", "nb_articles", "region"] + (["retard_j"] if apres else []) + [col_score]
    st.dataframe(haut.head(50)[ordre].rename(columns=noms), hide_index=True)
    st.download_button("Télécharger la liste (CSV)",
                       haut.rename(columns={**noms, "id_commande": "Référence"}).to_csv(index=False)
                       .encode("utf-8"), "commandes_a_risque.csv", "text/csv")
    st.caption("Démonstration sur des commandes passées : dans une utilisation réelle, "
               "la liste porterait sur les commandes en cours.")

    st.subheader("Un signal simple : le nombre d'articles")
    f = (sc.assign(articles=sc["nb_articles"].clip(upper=4).astype(int))
         .groupby("articles")["insatisfait_reel"].agg(["mean", "count"]).reset_index())
    f["articles"] = f["articles"].map({1: "1", 2: "2", 3: "3", 4: "4 ou plus"})
    st.plotly_chart(px.bar(f, x="articles", y="mean", text_auto=".0%",
                           labels={"articles": "Articles dans la commande",
                                   "mean": "Insatisfaits"}))
    st.caption("Sans aucun modèle : le taux d'insatisfaction double dès le deuxième article "
               "(11 % pour un article, 25 % pour deux).")
COULEURS_TENDANCE = {"en avance": "#2a9d8f", "dans le marché": "#8d99ae", "en retrait": "#e76f51"}


def page_tendances():
    st.title("Tendances par catégorie")
    tend = charger("SELECT * FROM tendances_categories")
    tend["categorie"] = referentiels.nommer(tend["categorie"], "categories", MARQUE.get("noms_categories"),
                                            mettre_en_forme=True)
    marche = (tend["croissance"] - tend["ecart_marche"]).iloc[0]

    st.write("On compare le chiffre d'affaires de juin à août 2018 à celui de juin à août 2017 "
             "(mêmes mois, pour neutraliser la saisonnalité), puis on le rapproche de la "
             "croissance de l'ensemble du marché.")

    k1, k2, k3 = st.columns(3)
    k1.metric("Croissance du marché", f"{marche:+.0%}")
    k2.metric("Catégories en avance", int((tend["tendance"] == "en avance").sum()))
    k3.metric("Catégories en retrait", int((tend["tendance"] == "en retrait").sum()))

    choix = st.multiselect("Tendance", list(COULEURS_TENDANCE), default=list(COULEURS_TENDANCE))
    t = tend[tend["tendance"].isin(choix)].sort_values("ecart_marche")

    g = px.bar(t, x="ecart_marche", y="categorie", orientation="h", color="tendance",
               color_discrete_map=COULEURS_TENDANCE,
               labels={"ecart_marche": "Écart de croissance avec le marché", "categorie": ""})
    g.update_xaxes(tickformat=".0%")
    g.update_layout(height=max(350, 24 * len(t)))
    st.plotly_chart(g)

    aff = t.sort_values("ecart_marche", ascending=False)[
        ["categorie", "ca_recent", "ca_avant", "croissance", "ecart_marche", "tendance"]].copy()
    aff["ca_recent"] = aff["ca_recent"].map(espace)
    aff["ca_avant"] = aff["ca_avant"].map(espace)
    aff["croissance"] = aff["croissance"].map(lambda v: f"{v:+.0%}")
    aff["ecart_marche"] = aff["ecart_marche"].map(lambda v: f"{v:+.0%}")
    st.dataframe(aff.rename(columns={
        "categorie": "Catégorie", "ca_recent": "CA juin-août 2018 (R$)",
        "ca_avant": "CA juin-août 2017 (R$)", "croissance": "Croissance",
        "ecart_marche": "Écart avec le marché", "tendance": "Tendance"}), hide_index=True)

    st.caption("Limites : comparaison sur trois mois seulement ; catégories de moins de 100 "
               "articles par période exclues ; seuil de ±20 points entre « dans le marché » et "
               "les autres tendances, choisi arbitrairement ; commandes livrées uniquement, ce qui "
               "sous-estime légèrement les mois les plus récents.")


# --------------------------------------------------------------------------- navigation

PAGES_GENERALES = ["Vue d'ensemble", "Explorer", "Produits et catégories", "Livraisons", "Satisfaction"]
pages = []
cmd_all = lignes_all = None
if ENTREPRISES:
    cmd_all, lignes_all = _donnees(str(DB), json.dumps(MARQUE.get("noms_regions")),
                                   json.dumps(MARQUE.get("noms_categories")))
    pages = ["Vue d'ensemble", "Explorer"]
    if an.produits_disponibles(lignes_all):
        pages.append("Produits et catégories")
    pages.append("Prévisions")
    if an.colonne_utile(cmd_all, "delai_livraison_j"):
        pages.append("Livraisons")
    if an.colonne_utile(cmd_all, "note_avis"):
        pages.append("Satisfaction")
    if "profil_segments_achat" in TABLES and "segments_clients" in TABLES:
        pages.append("Segments clients")
    if "scores_commandes" in TABLES:
        pages.append("Risque d'insatisfaction")
    if "tendances_categories" in TABLES:
        pages.append("Tendances")
if EST_DEV:
    pages += ["Comptes et marques", "Configurer une entreprise", "Synchronisation"]
page = st.sidebar.radio("Page", pages)
if page not in ("Comptes et marques", "Configurer une entreprise", "Synchronisation"):
    theme.entete(MARQUE, "Mode développeur" if EST_DEV else "")

if page in PAGES_GENERALES:
    base, filtre_livrees = an.commandes_analysees(cmd_all)
    mois = sorted(base["mois"].unique())
    depart = an.mois_de_depart(base)
    debut, fin = st.sidebar.select_slider("Période", options=mois, value=(depart, mois[-1]))
    c = base[(base["mois"] >= debut) & (base["mois"] <= fin)]
    st.sidebar.caption("Commandes livrées uniquement." if filtre_livrees else
                       "Toutes les commandes (aucun statut « livrée » défini pour cette entreprise).")
    if depart != mois[0]:
        st.sidebar.caption(f"Les mois avant {depart}, très peu actifs, sont écartés par défaut.")
    if c.empty:
        st.warning("Aucune commande sur cette période.")
    elif page == "Vue d'ensemble":
        vue_ensemble(c, DEVISE)
    elif page == "Explorer":
        page_explorer(c, lignes_all, DEVISE)
    elif page == "Produits et catégories":
        page_produits.page_produits(c, base, lignes_all, DEVISE)
    elif page == "Livraisons":
        page_livraisons(c)
    elif page == "Satisfaction":
        page_satisfaction(c)
elif page == "Prévisions":
    page_previsions.page_previsions(an.commandes_analysees(cmd_all)[0], lignes_all, DEVISE)
elif page == "Segments clients":
    page_segments()
elif page == "Risque d'insatisfaction":
    page_risque()
elif page == "Tendances":
    page_tendances()
elif page == "Comptes et marques" and EST_DEV:
    page_comptes.page_comptes(list(ENTREPRISES), UTILISATEUR)
elif page == "Configurer une entreprise" and EST_DEV:
    page_configuration()
elif page == "Synchronisation" and EST_DEV:
    page_synchronisation.page_synchronisation()

bloc_utilisateur()
