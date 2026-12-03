"""Page Streamlit « Prévisions » : chiffre d'affaires attendu et catégories porteuses."""
import sys
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

RACINE = Path(__file__).resolve().parents[1]
if str(RACINE) not in sys.path:
    sys.path.insert(0, str(RACINE))

import analyses as an  # noqa: E402
from src import prevision  # noqa: E402

COULEURS_PERSPECTIVE = {"porteuse": "#2A9D8F", "dans le marché": "#8D99AE", "en recul": "#E76F51"}


def _rgba(hex_couleur, alpha):
    c = hex_couleur.lstrip("#")
    r, g, b = (int(c[i:i + 2], 16) for i in (0, 2, 4))
    return f"rgba({r},{g},{b},{alpha})"


def _graphique(serie, res, ajustement):
    prev = res["prevision"]
    coef = 1 + ajustement
    couleur = px.defaults.color_discrete_sequence[0]
    hist = serie.iloc[-24:]
    x_hist = [str(p) for p in hist.index]
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=x_hist, y=hist.values, mode="lines+markers", name="Historique",
                             line=dict(color=couleur)))
    fig.add_trace(go.Scatter(x=prev["mois"], y=prev["haut"] * coef, mode="lines", line=dict(width=0),
                             showlegend=False, hoverinfo="skip"))
    fig.add_trace(go.Scatter(x=prev["mois"], y=prev["bas"] * coef, mode="lines", fill="tonexty",
                             line=dict(width=0), fillcolor=_rgba(couleur, 0.15), name="Fourchette indicative"))
    fig.add_trace(go.Scatter(x=[x_hist[-1]] + list(prev["mois"]), y=[hist.values[-1]] + list(prev["valeur"] * coef),
                             mode="lines+markers", name="Prévision", line=dict(color=couleur, dash="dash")))
    fig.update_layout(title="Chiffre d'affaires mensuel : historique et prévision", yaxis_title=None,
                      legend=dict(orientation="h", y=-0.15))
    return fig


def page_previsions(base, lignes, devise):
    st.title("Prévisions")
    st.write("Ce que les ventes devraient donner dans les mois à venir si les habitudes observées se "
             "poursuivent, et les catégories qui progressent le plus vite.")
    serie = prevision.serie_mensuelle(base["date_commande"], base["montant"])
    if len(serie) < prevision.MIN_MOIS:
        st.info(f"Il faut au moins {prevision.MIN_MOIS} mois complets d'historique pour prévoir : "
                f"cette entreprise en a {len(serie)}.")
        return

    c1, c2 = st.columns(2)
    horizon = c1.select_slider("Horizon de prévision (mois)", options=[3, 6, 9, 12], value=6)
    ajustement = c2.slider("Hypothèse d'évolution des ventes", -30, 30, 0, format="%d %%",
                           help="Pour simuler un scénario : une campagne de promotion (+10 %), "
                                "la perte d'un gros client (-15 %)...") / 100
    res = prevision.prevoir(serie, horizon)
    if res is None:
        st.warning("Historique insuffisant pour valider une méthode de prévision.")
        return
    prev, coef = res["prevision"], 1 + ajustement

    total = prev["valeur"].sum() * coef
    recent = serie.iloc[-horizon:].sum()
    k1, k2, k3 = st.columns(3)
    k1.metric(f"CA prévu sur {horizon} mois", an.montant(total, devise),
              f"{total / recent - 1:+.0%} vs {horizon} derniers mois" if recent > 0 else None)
    k2.metric(f"Fiabilité (erreur moyenne {res['erreur']:.0%} sur le passé)", res["qualite"].capitalize())
    k3.metric("Historique utilisé", f"{len(serie)} mois")

    st.subheader("Ce que disent les données")
    for p in an.textes_previsions(res, serie, horizon, devise, ajustement):
        st.markdown(f"- {an.echapper(p)}")
    st.plotly_chart(_graphique(serie, res, ajustement))

    st.subheader("Chiffre d'affaires possible sur une période")
    debut, fin = st.select_slider("Période à estimer", options=list(prev["mois"]),
                                  value=(prev["mois"].iloc[0], prev["mois"].iloc[-1]))
    sel = prev[(prev["mois"] >= debut) & (prev["mois"] <= fin)]
    st.markdown(an.echapper(
        f"Du **{debut}** au **{fin}** : environ **{an.montant(sel['valeur'].sum() * coef, devise)}**, "
        f"avec une fourchette indicative de {an.montant(sel['bas'].sum() * coef, devise)} "
        f"à {an.montant(sel['haut'].sum() * coef, devise)}."))

    with st.expander("Comment la prévision est calculée et vérifiée"):
        st.write("Plusieurs méthodes simples sont mises en concurrence. Chacune est testée sur le passé : "
                 "on cache les derniers mois, on les prévoit, puis on compare à ce qui s'est réellement "
                 "passé. La méthode la plus fiable est retenue. L'erreur est l'écart moyen en pourcentage "
                 "des ventes réelles.")
        tab = res["comparaison"].assign(erreur=lambda d: d["erreur"].map(lambda v: f"{v:.1%}"),
                                        retenue=lambda d: d["retenue"].map({True: "oui", False: ""}))
        st.dataframe(tab.rename(columns={"methode": "Méthode", "erreur": "Erreur sur le passé",
                                         "n_tests": "Tests", "retenue": "Retenue"}), hide_index=True)
        st.caption("Les méthodes ne connaissent ni les promotions, ni la concurrence, ni les ruptures de "
                   "stock : c'est une extrapolation de l'historique. La fourchette est calculée à partir "
                   "des erreurs observées sur le passé.")

    _section_categories(base, lignes, horizon, devise)


def _section_categories(base, lignes, horizon, devise):
    st.header("Catégories porteuses")
    if lignes is None or "categorie" not in lignes.columns:
        st.info("Pas de catégories de produits dans les données de cette entreprise.")
        return
    l = lignes.merge(base[["id_commande", "date_commande"]], on="id_commande")
    tab, marche = prevision.previsions_categories(l, horizon)
    if tab is None:
        st.info("Pas assez d'historique par catégorie pour établir des perspectives "
                f"({prevision.MIN_MOIS} mois d'activité minimum).")
        return
    for p in an.textes_categories(tab, marche, horizon, devise):
        st.markdown(f"- {an.echapper(p)}")
    g = px.bar(tab.sort_values("ecart_marche"), x="ecart_marche", y="categorie", orientation="h",
               color="perspective", color_discrete_map=COULEURS_PERSPECTIVE,
               labels={"ecart_marche": "Écart de croissance attendue avec l'ensemble", "categorie": "",
                       "perspective": ""})
    g.update_xaxes(tickformat=".0%")
    g.update_layout(height=max(350, 28 * len(tab)))
    st.plotly_chart(g)
    aff = pd.DataFrame({
        "Catégorie": tab["categorie"], f"CA des {horizon} derniers mois": tab["ca_recent"].map(an.espace),
        f"CA prévu sur {horizon} mois": tab["ca_prevu"].map(an.espace),
        "Croissance attendue": tab["croissance"].map(lambda v: f"{v:+.0%}"),
        "Écart avec l'ensemble": tab["ecart_marche"].map(lambda v: f"{v:+.0%}"),
        "Perspective": tab["perspective"], "Erreur sur le passé": tab["erreur"].map(lambda v: f"{v:.0%}")})
    st.dataframe(aff, hide_index=True)
    st.download_button("Télécharger le tableau (CSV)", aff.to_csv(index=False).encode("utf-8"),
                       "categories_porteuses.csv", "text/csv")
    st.caption("Les catégories sont classées sur leur croissance attendue, pas sur leur rentabilité : "
               "les marges ne figurent pas dans les données. Seules les catégories les plus vendues et "
               "ayant assez d'historique sont analysées.")