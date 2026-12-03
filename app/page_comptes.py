"""Page développeur : identité visuelle des entreprises et comptes utilisateurs."""
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

RACINE = Path(__file__).resolve().parents[1]
if str(RACINE) not in sys.path:
    sys.path.insert(0, str(RACINE))

import theme  # noqa: E402
from src import auth, marque  # noqa: E402


def _onglet_marques(entreprises):
    st.write("Ce que voit l'entreprise : son nom, son logo et sa couleur d'accent, en haut de son tableau "
             "de bord et dans ses graphiques.")
    if not entreprises:
        st.info("Aucune entreprise importée pour l'instant.")
        return
    nom = st.selectbox("Entreprise", entreprises, key="marque_entreprise")
    actuelle = marque.charger_marque(nom)
    with st.form(f"form_marque_{nom}"):
        c1, c2, c3 = st.columns([2, 1, 1])
        nom_affiche = c1.text_input("Nom affiché", value=actuelle["nom_affiche"])
        couleur = c2.color_picker("Couleur d'accent", value=actuelle["couleur"])
        devise = c3.text_input("Devise", value=actuelle["devise"], placeholder="€, $, R$...")
        logo = st.file_uploader("Logo (PNG, JPG ou WEBP, 2 Mo maximum)", type=["png", "jpg", "jpeg", "webp"])
        envoye = st.form_submit_button("Enregistrer", type="primary")
    if envoye:
        try:
            marque.enregistrer_marque(nom, nom_affiche, couleur, devise,
                                      logo.getvalue() if logo else None, logo.name if logo else None)
            st.success("Identité enregistrée.")
            actuelle = marque.charger_marque(nom)
        except marque.ErreurMarque as e:
            st.error(str(e))
    st.caption("Aperçu de l'en-tête vu par l'entreprise :")
    theme.entete(actuelle, "Aperçu")
    if not (RACINE / "config" / f"{nom}.yaml").exists():
        st.warning(f"Pas de fichier config/{nom}.yaml : importe d'abord cette entreprise avec la page "
                   "« Configurer une entreprise ».")


def _onglet_comptes(entreprises, utilisateur_courant):
    comptes = auth.lister()
    if comptes:
        st.dataframe(pd.DataFrame(comptes).rename(columns={
            "identifiant": "Identifiant", "role": "Rôle", "entreprise": "Entreprise",
            "nom_affiche": "Nom affiché"}), hide_index=True)

    st.subheader("Créer un compte")
    with st.form("form_creation", clear_on_submit=True):
        c1, c2 = st.columns(2)
        identifiant = c1.text_input("Identifiant", help="Minuscules, chiffres, point, tiret.")
        nom = c2.text_input("Nom affiché")
        c3, c4 = st.columns(2)
        role = c3.selectbox("Rôle", auth.ROLES, format_func=lambda r: {
            "developpeur": "Développeur (voit tout)", "entreprise": "Entreprise (ses données seulement)"}[r])
        entreprise = c4.selectbox("Entreprise rattachée (rôle entreprise)", [""] + list(entreprises))
        c5, c6 = st.columns(2)
        mdp = c5.text_input("Mot de passe", type="password")
        mdp2 = c6.text_input("Confirmer le mot de passe", type="password")
        cree = st.form_submit_button("Créer le compte", type="primary")
    if cree:
        try:
            if mdp != mdp2:
                raise auth.ErreurCompte("Les deux mots de passe sont différents.")
            auth.creer(identifiant, mdp, role, entreprise or None, nom or None)
            st.success(f"Compte « {identifiant.strip().lower()} » créé.")
            st.rerun()
        except auth.ErreurCompte as e:
            st.error(str(e))

    if comptes:
        st.subheader("Modifier ou supprimer un compte")
        ids = [c["identifiant"] for c in comptes]
        cible = st.selectbox("Compte", ids, key="compte_cible")
        a, b = st.columns(2)
        with a.form("form_mdp", clear_on_submit=True):
            nouveau = st.text_input("Nouveau mot de passe", type="password")
            if st.form_submit_button("Changer le mot de passe"):
                try:
                    auth.changer_mot_de_passe(cible, nouveau)
                    st.success("Mot de passe modifié.")
                except auth.ErreurCompte as e:
                    st.error(str(e))
        with b.form("form_suppression"):
            st.write(" ")
            if st.form_submit_button("Supprimer ce compte"):
                if cible == utilisateur_courant["identifiant"]:
                    st.error("Tu ne peux pas supprimer le compte avec lequel tu es connecté.")
                else:
                    try:
                        auth.supprimer(cible)
                        st.rerun()
                    except auth.ErreurCompte as e:
                        st.error(str(e))


def page_comptes(entreprises, utilisateur_courant):
    st.title("Comptes et marques")
    t1, t2 = st.tabs(["Identité des entreprises", "Comptes utilisateurs"])
    with t1:
        _onglet_marques(entreprises)
    with t2:
        _onglet_comptes(entreprises, utilisateur_courant)