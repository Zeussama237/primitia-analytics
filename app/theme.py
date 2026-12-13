"""Apparence du dashboard : style sobre, couleur d'accent par entreprise, en-tête avec logo, graphiques."""
import base64
import copy
import html
import mimetypes

import plotly.express as px
import plotly.graph_objects as go
import plotly.io as pio
import streamlit as st

COULEUR_DEFAUT = "#1F4E79"
POLICE = '"Segoe UI", "Helvetica Neue", Arial, system-ui, sans-serif'
COMPLEMENTS = ["#2A9D8F", "#E9C46A", "#E76F51", "#8D99AE", "#6A4C93", "#4D908E", "#F4A261"]

CSS = """
<style>
html, body, [class*="css"], .stMarkdown, button, input, textarea { font-family: %POLICE%; }
.block-container { padding-top: 1.6rem; padding-bottom: 3rem; max-width: 1180px; }
h1 { font-weight: 650; letter-spacing: -0.015em; font-size: 1.9rem; margin-bottom: .2rem; }
h2, h3 { font-weight: 600; letter-spacing: -0.01em; color: #1B2430; }
hr { border-color: #E6E9EF; }

/* cartes d'indicateurs */
[data-testid="stMetric"] {
    background: #FFFFFF; border: 1px solid #E6E9EF; border-left: 4px solid %COULEUR%;
    border-radius: 10px; padding: 14px 18px; box-shadow: 0 1px 2px rgba(16,24,40,.05);
}
[data-testid="stMetricLabel"] p { color: #5B6675; font-size: .82rem; font-weight: 500; }
[data-testid="stMetricValue"] { font-size: 1.5rem; font-weight: 650; color: #1B2430; line-height: 1.25; }
/* un grand nombre ne doit jamais être coupé par des « ... » : il passe à la ligne avant la devise */
[data-testid="stMetricValue"], [data-testid="stMetricValue"] * {
    overflow: visible !important; text-overflow: clip !important; white-space: normal !important;
}

/* barre latérale */
[data-testid="stSidebar"] { border-right: 1px solid #E6E9EF; }
[data-testid="stSidebar"] .block-container { padding-top: 1rem; }

/* tableaux, graphiques, boutons */
[data-testid="stDataFrame"] { border: 1px solid #E6E9EF; border-radius: 10px; overflow: hidden; }
.stButton > button, .stDownloadButton > button, [data-testid="stFormSubmitButton"] > button {
    border-radius: 8px; font-weight: 600;
}
.stCaption, [data-testid="stCaptionContainer"] { color: #667085; }

/* en-tête */
.bandeau { display: flex; align-items: center; gap: 16px; padding: 4px 0 18px 0; margin-bottom: 18px;
           border-bottom: 2px solid %COULEUR%; }
.bandeau img { height: 46px; max-width: 160px; object-fit: contain; }
.pastille { width: 46px; height: 46px; border-radius: 12px; background: %COULEUR%; color: #fff;
            display: flex; align-items: center; justify-content: center; font-weight: 700; font-size: 1.3rem; }
.bandeau .nom { font-size: 1.35rem; font-weight: 650; color: #1B2430; line-height: 1.2; }
.bandeau .sous { font-size: .85rem; color: #667085; }
.etiquette { margin-left: auto; font-size: .72rem; font-weight: 600; letter-spacing: .04em;
             text-transform: uppercase; color: %COULEUR%; border: 1px solid %COULEUR%;
             border-radius: 999px; padding: 3px 10px; }

/* page de connexion */
.carte-connexion { text-align: center; margin: 6vh 0 18px 0; }
.carte-connexion .titre { font-size: 1.9rem; font-weight: 700; color: #1B2430; letter-spacing: -.02em; }
.carte-connexion .sous { color: #667085; margin-top: 4px; }
%MASQUER%
</style>
"""

MASQUER_BARRE = """
#MainMenu, footer, [data-testid="stToolbar"], [data-testid="stDecoration"],
[data-testid="stStatusWidget"] { visibility: hidden; height: 0; }
"""


def palette(couleur):
    return [couleur] + COMPLEMENTS


def _melanger(couleur, part_blanc):
    c = couleur.lstrip("#")
    rgb = [int(c[i:i + 2], 16) for i in (0, 2, 4)]
    mix = [round(v + (255 - v) * part_blanc) for v in rgb]
    return "#" + "".join(f"{v:02X}" for v in mix)


def appliquer_plotly(couleur):
    """Graphiques sobres : fond transparent, grille légère, couleur de l'entreprise en premier."""
    modele = copy.deepcopy(pio.templates["plotly_white"])
    modele.layout.update(
        font=dict(family=POLICE, color="#1B2430", size=13),
        title=dict(font=dict(size=16), x=0, xanchor="left"),
        colorway=palette(couleur),
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        margin=dict(t=56, l=10, r=10, b=10),
        xaxis=dict(gridcolor="#EEF0F4", zeroline=False, linecolor="#D5DAE1"),
        yaxis=dict(gridcolor="#EEF0F4", zeroline=False, linecolor="#D5DAE1"),
        legend=dict(title=dict(text="")),
    )
    pio.templates["primitia"] = modele
    px.defaults.template = "primitia"
    px.defaults.color_discrete_sequence = palette(couleur)
    px.defaults.color_continuous_scale = [[0, _melanger(couleur, 0.92)], [1, couleur]]


def appliquer(couleur=COULEUR_DEFAUT, masquer_barre=False):
    """Injecte le style et le thème des graphiques."""
    css = CSS.replace("%POLICE%", POLICE).replace("%COULEUR%", couleur) \
        .replace("%MASQUER%", MASQUER_BARRE if masquer_barre else "")
    st.markdown(css, unsafe_allow_html=True)
    appliquer_plotly(couleur)


@st.cache_data
def _logo_en_base64(chemin, modifie):
    type_mime = mimetypes.guess_type(chemin)[0] or "image/png"
    with open(chemin, "rb") as f:
        return f"data:{type_mime};base64," + base64.b64encode(f.read()).decode()


def entete(marque, etiquette="", sous_titre="Tableau de bord commercial"):
    """Bandeau en haut de page : logo (ou initiale), nom de l'entreprise, étiquette facultative."""
    nom = html.escape(marque["nom_affiche"])
    if marque.get("logo"):
        chemin = str(marque["logo"])
        import os
        visuel = f'<img src="{_logo_en_base64(chemin, os.path.getmtime(chemin))}" alt="logo">'
    else:
        visuel = f'<div class="pastille">{html.escape(marque["nom_affiche"][:1].upper() or "?")}</div>'
    badge = f'<div class="etiquette">{html.escape(etiquette)}</div>' if etiquette else ""
    st.markdown(f'<div class="bandeau">{visuel}<div><div class="nom">{nom}</div>'
                f'<div class="sous">{html.escape(sous_titre)}</div></div>{badge}</div>',
                unsafe_allow_html=True)
