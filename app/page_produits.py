"""Page Streamlit « Produits et catégories » : chiffre d'affaires et quantités par catégorie et par produit."""
import sys
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

RACINE = Path(__file__).resolve().parents[1]
if str(RACINE) not in sys.path:
    sys.path.insert(0, str(RACINE))

import analyses as an  # noqa: E402


def _tableau(df, devise):
    """Tableau lisible : nombres mis en forme, colonnes en français."""
    t = pd.DataFrame({"Produit": df["produit"]})
    if "categorie" in df.columns and df["categorie"].notna().any():
        t["Catégorie"] = df["categorie"]
    t["Chiffre d'affaires" + (f" ({devise})" if devise else "")] = df["ca"].map(an.espace)
    t["Quantités vendues"] = df["quantite"].map(an.espace)
    t["Commandes"] = df["commandes"].map(an.espace)
    return t


def _barres(df, colonne, titre, devise):
    etiquette = "Chiffre d'affaires" + (f" ({devise})" if devise else "") if colonne == "ca" else "Quantités vendues"
    graphique = df.iloc[::-1]  # le premier en haut
    fig = px.bar(graphique, x=colonne, y="produit", orientation="h", title=titre,
                 labels={colonne: etiquette, "produit": ""})
    fig.update_layout(height=max(280, 34 * len(df) + 110), yaxis=dict(automargin=True))
    return fig


def page_produits(c, base, lignes, devise):
    """c : commandes de la période choisie ; base : toutes les commandes analysées (pour la première vente
    de chaque produit) ; lignes : lignes de commande de l'entreprise."""
    st.title("Produits et catégories")
    historique = an.preparer_produits(lignes, base)
    periode = historique[historique["id_commande"].isin(set(c["id_commande"]))]
    a_categories = "categorie" in an.dimensions_disponibles(None, historique)
    a_produits = historique["_cle"].notna().mean() >= 0.5
    if "quantite" not in lignes.columns:
        st.caption("Aucune quantité dans les données : chaque ligne de commande compte pour une unité.")

    f1, f2, f3 = st.columns([3, 2, 2])
    categories = []
    if a_categories:
        options = sorted(x for x in periode["categorie"].dropna().unique())
        categories = f1.multiselect("Catégories (vide = toutes)", options)
    mesure = f2.radio("Classer les produits par", list(an.MESURES_PRODUIT), horizontal=True,
                      format_func=an.MESURES_PRODUIT.get)
    nombre = f3.slider("Nombre de produits affichés", 5, 30, 10)

    l = an.filtrer_categories(periode, categories)
    if l.empty:
        st.warning("Aucune vente pour cette sélection sur la période choisie.")
        return
    total_ca = float(periode["prix"].sum())
    resume = an.resume_produits(l) if a_produits else pd.DataFrame()
    date_fin = base["date_commande"].max()

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Chiffre d'affaires", an.montant(l["prix"].sum(), devise))
    k2.metric("Quantités vendues", an.espace(l["quantite"].sum()))
    k3.metric("Commandes", an.espace(l["id_commande"].nunique()))
    k4.metric("Part du chiffre d'affaires", an.pourcent(l["prix"].sum() / total_ca) if total_ca else "n/d")

    for p in an.texte_produits(l, total_ca, categories, resume, devise, nombre, date_fin):
        st.markdown(f"- {an.echapper(p)}")

    if a_produits:
        st.subheader("Produits qui se vendent le plus")
        haut = an.classer_produits(resume, mesure, nombre)
        st.plotly_chart(_barres(haut, mesure, f"Top {len(haut)} par {an.MESURES_PRODUIT[mesure].lower()}", devise))
        st.dataframe(_tableau(haut, devise), hide_index=True)

        st.subheader("Produits qui se vendent le moins")
        exclure = st.checkbox(f"Écarter les produits en vente depuis moins de {an.JOURS_PRODUIT_RECENT} jours",
                              value=True,
                              help="Un produit récent n'a pas eu le temps de se vendre : le comparer aux autres "
                                   "serait injuste. La première vente est cherchée sur tout l'historique.")
        resume["premiere_vente"] = resume["_cle"].map(an.premieres_ventes(historique))  # sur tout l'historique
        bas = an.classer_produits(resume, mesure, nombre, plus_vendus=False, date_fin=date_fin,
                                  exclure_recents=exclure)
        st.dataframe(_tableau(bas, devise), hide_index=True)
        st.caption("Seuls les produits vendus au moins une fois sur la période apparaissent : un produit "
                   "jamais vendu n'est pas visible dans les ventes (il faudrait le catalogue de l'entreprise).")
    else:
        st.info("Les données n'ont ni identifiant ni nom de produit : le classement par produit n'est pas "
                "disponible, seul le détail par catégorie l'est.")

    if a_categories:
        st.subheader("Par catégorie")
        cat = an.par_categorie(periode)
        colonne = "ca" if mesure == "ca" else "quantite"
        fig = px.bar(cat.head(15).iloc[::-1], x=colonne, y="categorie", orientation="h",
                     labels={colonne: an.MESURES_PRODUIT[mesure], "categorie": ""})
        fig.update_layout(height=max(280, 30 * min(len(cat), 15) + 110), yaxis=dict(automargin=True))
        st.plotly_chart(fig)
        t = pd.DataFrame({"Catégorie": cat["categorie"],
                          "Chiffre d'affaires" + (f" ({devise})" if devise else ""): cat["ca"].map(an.espace),
                          "Quantités vendues": cat["quantite"].map(an.espace),
                          "Commandes": cat["commandes"].map(an.espace),
                          "Produits": cat["produits"].map(an.espace),
                          "Part du CA": cat["part_ca"].map(an.pourcent)})
        st.dataframe(t, hide_index=True)

    st.subheader("Évolution mensuelle de la sélection")
    evo = an.evolution_mensuelle(l, "ca" if mesure == "ca" else "quantite")
    st.plotly_chart(px.bar(evo, x="mois", y="valeur", labels={"valeur": an.MESURES_PRODUIT[mesure], "mois": "Mois"}))
