"""Page de connexion : identifiant et mot de passe, avec blocage temporaire après des échecs répétés."""
import sys
import time
from pathlib import Path

import streamlit as st

RACINE = Path(__file__).resolve().parents[1]
if str(RACINE) not in sys.path:
    sys.path.insert(0, str(RACINE))

import theme  # noqa: E402
from src import auth  # noqa: E402

MAX_ECHECS = 5
BLOCAGE_SECONDES = 60


def deconnecter():
    st.session_state.clear()
    st.rerun()


def page_connexion():
    theme.appliquer(theme.COULEUR_DEFAUT, masquer_barre=True)
    _, centre, _ = st.columns([1, 1.3, 1])
    with centre:
        st.markdown('<div class="carte-connexion"><div class="titre">Primitia</div>'
                    '<div class="sous">Plateforme décisionnelle pour les PME</div></div>',
                    unsafe_allow_html=True)
        if not auth.charger():
            st.info("Aucun compte n'existe encore. Crée le premier compte développeur dans un terminal :\n\n"
                    "`python -m src.auth creer <identifiant> --role developpeur`")
            return
        bloque = st.session_state.get("bloque_jusqua", 0) - time.time()
        with st.form("connexion"):
            identifiant = st.text_input("Identifiant")
            mot_de_passe = st.text_input("Mot de passe", type="password")
            envoye = st.form_submit_button("Se connecter", type="primary", disabled=bloque > 0)
        if bloque > 0:
            st.error(f"Trop de tentatives. Réessaie dans {int(bloque) + 1} secondes.")
        elif envoye:
            utilisateur = auth.authentifier(identifiant, mot_de_passe)
            if utilisateur:
                st.session_state.clear()
                st.session_state["utilisateur"] = utilisateur
                st.rerun()
            echecs = st.session_state.get("echecs", 0) + 1
            st.session_state["echecs"] = echecs
            if echecs >= MAX_ECHECS:
                st.session_state["bloque_jusqua"] = time.time() + BLOCAGE_SECONDES
                st.session_state["echecs"] = 0
            st.error("Identifiant ou mot de passe incorrect.")