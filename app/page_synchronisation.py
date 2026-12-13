"""Page développeur « Synchronisation » : connecter une entreprise à sa base de données, choisir les champs,
régler la fréquence de mise à jour, lancer une synchronisation et consulter le journal.

Le mot de passe de la base n'est jamais écrit dans la configuration de l'entreprise : il est enregistré à part
(src/secrets_entreprise.py). La planification elle-même est faite par le système (voir l'onglet « Suivi »)."""
import json
import os
import sys
from datetime import datetime, time
from pathlib import Path

import pandas as pd
import streamlit as st
import yaml

RACINE = Path(__file__).resolve().parents[1]
if str(RACINE) not in sys.path:
    sys.path.insert(0, str(RACINE))

import page_configuration as pc  # noqa: E402
from src import secrets_entreprise, synchro  # noqa: E402
from src.ingestion import connecteur, detection  # noqa: E402

SGBD = {"postgresql": "PostgreSQL", "mysql": "MySQL / MariaDB", "mssql": "SQL Server",
        "sqlite": "SQLite (fichier, pour les essais)"}
FREQUENCES = {"manuel": "À la demande seulement", "heure": "Toutes les heures", "jour": "Chaque jour",
              "semaine": "Chaque semaine", "mois": "Chaque mois"}
JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
AUCUN = "(aucun)"


def _date(iso):
    return datetime.fromisoformat(iso).strftime("%d/%m/%Y %H:%M") if iso else "jamais"


def _planification(cle, actuelle=None):
    """Champs de choix de la fréquence. Retourne le dictionnaire de planification."""
    actuelle = actuelle or {"frequence": "jour", "heure": "00:00"}
    f = st.selectbox("Fréquence de mise à jour", list(FREQUENCES), format_func=FREQUENCES.get,
                     index=list(FREQUENCES).index(actuelle.get("frequence", "manuel")), key=f"freq_{cle}")
    sync = {"frequence": f}
    c1, c2 = st.columns(2)
    if f in ("jour", "semaine", "mois"):
        h, m = (int(x) for x in str(actuelle.get("heure", "00:00")).split(":"))
        sync["heure"] = c1.time_input("Heure", value=time(h, m), key=f"heure_{cle}").strftime("%H:%M")
    if f == "semaine":
        sync["jour_semaine"] = c2.selectbox("Jour", range(7), format_func=JOURS.__getitem__,
                                            index=int(actuelle.get("jour_semaine", 0)), key=f"js_{cle}")
    if f == "mois":
        sync["jour_mois"] = c2.number_input("Jour du mois", 1, 31, int(actuelle.get("jour_mois", 1)),
                                            key=f"jm_{cle}")
    return sync


def _afficher_resultat(r):
    if r["statut"] == "ok":
        st.success(f"Synchronisation réussie : {r['ajoutees']} ligne(s) ajoutée(s), {r['modifiees']} modifiée(s), "
                   f"{r['lignes_totales']} lignes au total, {r['commandes']} commandes.")
        for a in r.get("alertes", []):
            st.warning(a)
    else:
        st.error(f"Échec : {r['erreur']}")


# --------------------------------------------------------------------------- onglet Suivi

def _suivi(racine):
    entreprises = synchro.entreprises_planifiees(racine)
    if not entreprises:
        st.info("Aucune entreprise n'est encore connectée à une base de données. "
                "Utilise l'onglet « Connecter une entreprise ».")
        return
    maintenant = datetime.now()
    lignes = []
    for nom, cfg in entreprises.items():
        etat = synchro.lire_etat(synchro.dossier_entreprise(nom, racine))
        sync = cfg.get("synchronisation") or {"frequence": "manuel"}
        suivante = synchro.prochaine_echeance(sync, maintenant)
        due = synchro.est_due(sync, etat.get("derniere"), maintenant)
        lignes.append({"Entreprise": nom, "Base": SGBD.get(cfg["source"].get("sgbd"), "?"),
                       "Fréquence": FREQUENCES.get(sync.get("frequence"), "?"),
                       "Dernière réussite": _date(etat.get("derniere")),
                       "Prochaine échéance": suivante.strftime("%d/%m/%Y %H:%M") if suivante else "—",
                       "État": "Erreur" if etat.get("statut") == "erreur" else "En retard" if due else "À jour"})
    st.dataframe(pd.DataFrame(lignes), hide_index=True)

    nom = st.selectbox("Entreprise", list(entreprises), key="sync_nom")
    cfg, source = entreprises[nom], entreprises[nom]["source"]
    dossier = synchro.dossier_entreprise(nom, racine)
    etat = synchro.lire_etat(dossier)
    st.caption(f"Source : {SGBD.get(source.get('sgbd'), '?')}"
               + (f", base « {source['base']} » sur {source['hote']}" if source.get("hote") else "")
               + f" – {'requête' if source.get('requete') else 'table « ' + str(source.get('table')) + ' »'}."
               + (f" Repère : {source['colonne_repere']}." if source.get("colonne_repere")
                  else " Pas de repère : la table est relue en entier à chaque fois."))
    if etat.get("statut") == "erreur":
        st.error(f"Dernière erreur : {etat.get('derniere_erreur', 'inconnue')}")

    b1, b2 = st.columns(2)
    if b1.button("Synchroniser maintenant", type="primary", key=f"go_{nom}"):
        with st.spinner("Lecture de la base de l'entreprise..."):
            _afficher_resultat(synchro.synchroniser(nom, racine))
    if b2.button("Relecture complète", key=f"complet_{nom}",
                 help="Ignore le repère et relit toute la source (à utiliser si la structure a changé)."):
        with st.spinner("Relecture complète..."):
            _afficher_resultat(synchro.synchroniser(nom, racine, complet=True))

    st.subheader("Fréquence")
    with st.container(border=True):
        sync = _planification(f"suivi_{nom}", cfg.get("synchronisation"))
        if st.button("Enregistrer la fréquence", key=f"freq_ok_{nom}"):
            try:
                synchro.regler_planification(nom, sync, racine)
                st.success("Fréquence enregistrée.")
            except synchro.ErreurSynchro as e:
                st.error(str(e))

    if source.get("sgbd") != "sqlite":
        st.subheader("Mot de passe de la base")
        variable = secrets_entreprise.variable_environnement(nom)
        if os.environ.get(variable):
            st.info(f"Un mot de passe est défini par la variable d'environnement {variable} : "
                    "elle a priorité sur le fichier.")
        with st.form(f"mdp_{nom}", clear_on_submit=True):
            mdp = st.text_input("Nouveau mot de passe", type="password")
            if st.form_submit_button("Enregistrer le mot de passe") and mdp:
                secrets_entreprise.enregistrer_mot_de_passe(nom, mdp, racine)
                st.success("Mot de passe enregistré (jamais affiché ni écrit dans la configuration).")

    st.subheader("Journal")
    journal = synchro.lire_journal(nom, racine)
    if journal:
        st.dataframe(pd.DataFrame([{"Début": _date(j["debut"]), "Fin": _date(j["fin"]), "Résultat": j["statut"],
                                    "Lignes ajoutées": j.get("ajoutees", ""), "Modifiées": j.get("modifiees", ""),
                                    "Complète": "oui" if j.get("complet") else "",
                                    "Erreur": j.get("erreur", "")} for j in journal]), hide_index=True)
    else:
        st.caption("Aucune synchronisation pour l'instant.")

    with st.expander("Comment planifier automatiquement"):
        st.write("Streamlit ne lance pas les mises à jour tout seul : c'est une tâche planifiée du système qui "
                 "appelle la commande ci-dessous (par exemple toutes les heures). Elle ne synchronise que les "
                 "entreprises dont l'échéance est passée.")
        st.code("python -m src.synchro", language="powershell")
        st.caption("Windows : planificateur de tâches, action « démarrer un programme », dossier de départ = "
                   "la racine du projet. Linux : cron.")


# --------------------------------------------------------------------------- onglet Connecter

def _signature(nom, source):
    return json.dumps({"nom": nom, **{k: source.get(k) for k in sorted(source)}}, sort_keys=True, default=str)


def _connexion(racine):
    st.header("1. Connexion à la base de l'entreprise")
    c1, c2 = st.columns(2)
    saisi = c1.text_input("Nom de l'entreprise", key="cx_nom")
    nom = detection.nom_valide(saisi) if saisi else ""
    if saisi and nom != saisi:
        c1.caption(f"Nom utilisé : **{nom}**")
    sgbd = c2.selectbox("Type de base", list(SGBD), format_func=SGBD.get, key="cx_sgbd")
    source, mdp = {"sgbd": sgbd}, None
    if sgbd == "sqlite":
        source["fichier"] = st.text_input("Chemin du fichier SQLite", key="cx_fichier")
    else:
        a, b = st.columns([3, 1])
        source["hote"] = a.text_input("Adresse du serveur (hôte)", key="cx_hote")
        source["port"] = int(b.number_input("Port", 1, 65535, connecteur.PORTS[sgbd], key=f"cx_port_{sgbd}"))
        a, b = st.columns(2)
        source["base"] = a.text_input("Nom de la base", key="cx_base")
        source["utilisateur"] = b.text_input("Utilisateur (compte en lecture seule)", key="cx_user")
        mdp = st.text_input("Mot de passe", type="password", key="cx_mdp",
                            help="Enregistré à part, jamais dans le fichier de configuration.")
    if st.button("Tester la connexion", key="cx_test"):
        if not nom:
            st.error("Donne d'abord un nom à l'entreprise.")
        else:
            moteur = None
            try:
                moteur = connecteur.moteur(source, mdp)
                ok, message = connecteur.tester_connexion(moteur, mdp)
                if ok:
                    st.session_state["cx"] = {"signature": _signature(nom, source),
                                              "tables": connecteur.lister_tables(moteur)}
                else:
                    st.session_state.pop("cx", None)
                    st.error(message)
            except connecteur.ErreurConnexion as e:
                st.session_state.pop("cx", None)
                st.error(str(e))
            except Exception as e:  # noqa: BLE001
                st.session_state.pop("cx", None)
                st.error(connecteur.nettoyer_message(e, mdp))
            finally:
                if moteur is not None:
                    moteur.dispose()
    etat = st.session_state.get("cx")
    if not etat or etat["signature"] != _signature(nom, source):
        st.info("Teste la connexion pour continuer.")
        return None
    st.success(f"Connexion réussie : {len(etat['tables'])} table(s) ou vue(s) visibles.")
    return nom, source, mdp, etat["tables"]


def _donnees(source, mdp, tables):
    st.header("2. Données à lire")
    mode = st.radio("Source des ventes", ["Une table ou une vue", "Une requête SQL (SELECT)"], horizontal=True,
                    key="cx_mode")
    if mode.startswith("Une table"):
        if not tables:
            st.warning("Aucune table visible avec ce compte.")
            return None
        source["table"] = st.selectbox("Table ou vue", tables, key="cx_table")
    else:
        source["requete"] = st.text_area("Requête", key="cx_requete", height=130,
                                         placeholder="SELECT numero AS facture, client, date_vente, total FROM ventes")
        try:
            connecteur.verifier_requete(source["requete"])
        except connecteur.ErreurConnexion as e:
            if source["requete"].strip():
                st.error(str(e))
            return None
    cle = json.dumps({k: source.get(k) for k in ("table", "requete")}, sort_keys=True)
    if st.button("Lire un aperçu (50 lignes)", key="cx_apercu_bouton"):
        moteur = None
        try:
            moteur = connecteur.moteur(source, mdp)
            st.session_state["cx_apercu"] = (cle, connecteur.apercu(moteur, source, 50))
        except connecteur.ErreurConnexion as e:
            st.session_state.pop("cx_apercu", None)
            st.error(str(e))
        finally:
            if moteur is not None:
                moteur.dispose()
    apercu = st.session_state.get("cx_apercu")
    if not apercu or apercu[0] != cle:
        st.info("Lis un aperçu pour choisir la correspondance des champs.")
        return None
    st.dataframe(apercu[1].head(10), hide_index=True)
    return apercu[1]


def _regles(source, df, correspondance):
    st.header("4. Règles de mise à jour et de lecture")
    colonnes = list(df.columns)
    repere = st.selectbox("Colonne « date de modification » (ou numéro croissant)", [AUCUN] + colonnes, key="cx_repere",
                          help="Sert à ne relire que les lignes nouvelles ou modifiées. Sans repère, toute la "
                               "table est relue à chaque synchronisation : à éviter sur une grosse base.")
    if repere != AUCUN:
        source["colonne_repere"] = repere
    cle = st.multiselect("Identifiant unique d'une ligne (facultatif)", colonnes, key="cx_cle",
                         help="Permet de remplacer une ligne modifiée chez le client au lieu de l'ajouter.")
    if cle:
        source["cle"] = cle
    format_date = None
    if "date_commande" in correspondance:
        propose = detection.detecter_format_date(df[correspondance["date_commande"]])
        format_date = st.text_input("Format des dates (vide = lecture automatique)", value=propose or "",
                                    key="cx_fmt_date") or None
    statuts = None
    if "statut" in correspondance:
        valeurs = sorted(df[correspondance["statut"]].dropna().astype(str).unique())
        proposition = detection.proposer_statuts(valeurs)
        st.caption("Statuts vus dans l'aperçu. Les statuts non classés restent « en cours ».")
        statuts = {"livree": st.multiselect("Statuts d'une commande aboutie", valeurs, default=proposition["livree"],
                                            key="cx_st_livree"),
                   "echouee": st.multiselect("Statuts d'une commande annulée ou échouée", valeurs,
                                             default=proposition["echouee"], key="cx_st_echouee")}
    devise = st.text_input("Devise", key="cx_devise", placeholder="€, $, R$...") or None
    st.subheader("Fréquence de mise à jour")
    sync = _planification("connexion")
    return format_date, statuts, devise, sync


def _enregistrer(racine, nom, source, mdp, correspondance, regles):
    format_date, statuts, devise, sync = regles
    chemin = synchro.chemin_config(nom, racine)
    if chemin.exists():
        existant = yaml.safe_load(chemin.read_text(encoding="utf-8")) or {}
        if (existant.get("source") or {}).get("type") != "base":
            st.error(f"« {nom} » existe déjà et vient d'un fichier : choisis un autre nom.")
            return
    try:
        sync = synchro.valider_planification(sync)
        if mdp:
            secrets_entreprise.enregistrer_mot_de_passe(nom, mdp, racine)
        config = connecteur.construire_config_base(nom, source, correspondance, sync, format_date, statuts, devise)
        detection.ecrire_config(config, Path(racine) / "config")
    except (connecteur.ErreurConnexion, synchro.ErreurSynchro, ValueError) as e:
        st.error(str(e))
        return
    with st.spinner("Première synchronisation (lecture complète)..."):
        r = synchro.synchroniser(nom, racine, complet=True)
    _afficher_resultat(r)
    if r["statut"] == "ok":
        st.info("L'entreprise est prête : elle apparaît dans la liste des entreprises du tableau de bord "
                "(recharge la page si besoin). Tu peux régler son nom, son logo et sa couleur dans « Comptes et marques ».")


def _connecter(racine):
    ok = _connexion(racine)
    if ok is None:
        return
    nom, source, mdp, tables = ok
    df = _donnees(source, mdp, tables)
    if df is None:
        return
    correspondance, erreurs = pc._etape_correspondance({"df": df, "cle": f"db_{nom}"},
                                                       titre="3. Correspondance des champs",
                                                       source="de la table")
    regles = _regles(source, df, correspondance)
    st.header("5. Enregistrer et synchroniser")
    st.write("Enregistre la configuration (sans mot de passe), puis lit toute la base une première fois.")
    if st.button("Enregistrer et synchroniser", type="primary", disabled=bool(erreurs), key="cx_enregistrer"):
        _enregistrer(racine, nom, source, mdp, correspondance, regles)


# --------------------------------------------------------------------------- page

def page_synchronisation(racine=None):
    racine = Path(racine) if racine else RACINE
    st.title("Synchronisation des bases de données")
    st.caption("Réservé au développeur. Chaque entreprise a sa propre connexion, son propre mot de passe et son "
               "propre dossier de données : rien n'est partagé entre entreprises.")
    suivi, connecter = st.tabs(["Suivi", "Connecter une entreprise"])
    with suivi:
        _suivi(racine)
    with connecter:
        _connecter(racine)
