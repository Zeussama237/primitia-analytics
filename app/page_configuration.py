"""Page Streamlit « Configurer une entreprise » : choisir le fichier de la PME, renseigner la
correspondance de ses colonnes avec le dictionnaire de champs, puis lancer l'import."""
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

RACINE = Path(__file__).resolve().parents[1]
if str(RACINE) not in sys.path:
    sys.path.insert(0, str(RACINE))

from src.ingestion import detection  # noqa: E402
from src.ingestion.champs import CHAMPS, SECTIONS  # noqa: E402
from src.ingestion.importer import ErreurImport, importer  # noqa: E402

AUCUNE = "(aucune colonne)"
TOUTES = "(toutes les feuilles)"


@st.cache_data(show_spinner="Lecture du fichier...")
def _apercu(chemin, taille, feuille):
    return detection.apercu(chemin, feuille)


@st.cache_data(show_spinner="Lecture des statuts...")
def _statuts(chemins, tailles, colonne, feuille, encodage, separateur):
    return detection.valeurs_distinctes(list(chemins), colonne, feuille, encodage or "utf-8",
                                        separateur or ",")


@st.cache_data(show_spinner="Comparaison des fichiers...")
def _colonnes_fichiers(chemins, tailles, feuille):
    return detection.colonnes_des_fichiers(list(chemins), feuille)


EXTENSIONS = (".csv", ".txt", ".xlsx", ".xls")


def _dossier_source(nom):
    return RACINE / "data" / "entreprises" / nom / "source"


def _ajouter_fichiers(nom, fichiers):
    """Ajoute les fichiers téléversés au dossier de l'entreprise, sans toucher à ceux qui y sont déjà."""
    dossier = _dossier_source(nom)
    dossier.mkdir(parents=True, exist_ok=True)
    for f in fichiers:
        chemin = dossier / Path(f.name).name
        contenu = f.getvalue()
        if not chemin.exists() or chemin.stat().st_size != len(contenu):
            chemin.write_bytes(contenu)


def _fichiers_de(nom):
    dossier = _dossier_source(nom)
    if not dossier.exists():
        return []
    return sorted(p for p in dossier.iterdir() if p.suffix.lower() in EXTENSIONS)


def _etape_fichier():
    st.header("1. Entreprise et fichiers")
    c1, c2 = st.columns([1, 2])
    nom_saisi = c1.text_input("Nom de l'entreprise", placeholder="ex. boutique_demo")
    nom = detection.nom_valide(nom_saisi)
    if not nom:
        st.info("Saisis d'abord le nom de l'entreprise.")
        return None
    if nom != nom_saisi.strip():
        c1.caption(f"Nom utilisé pour les dossiers et fichiers : **{nom}**")
    ajoutes = c2.file_uploader(
        "Fichiers de ventes (CSV ou Excel) : tu peux en choisir plusieurs, et en ajouter d'autres plus tard",
        type=["csv", "txt", "xlsx", "xls"], accept_multiple_files=True, key=f"upload_{nom}")
    if ajoutes:
        _ajouter_fichiers(nom, ajoutes)

    disponibles = _fichiers_de(nom)
    if not disponibles:
        st.info("Téléverse au moins un fichier de ventes pour commencer.")
        return None

    st.write(f"**Fichiers de {nom}** : coche ceux à importer. Ils sont empilés, ils doivent donc avoir "
             "les mêmes colonnes (par exemple un fichier par année). Les lignes présentes dans deux "
             "fichiers (périodes qui se chevauchent) ne sont comptées qu'une fois.")
    noms_fichiers = [p.name for p in disponibles]
    cle_liste = f"{nom}_{'|'.join(noms_fichiers)}"
    choisis = st.multiselect("Fichiers à importer", noms_fichiers, default=noms_fichiers,
                             key=f"choix_{cle_liste}")
    if len(choisis) < len(noms_fichiers) and st.button("Retirer de l'entreprise les fichiers non cochés"):
        for p in disponibles:
            if p.name not in choisis:
                p.unlink()
        st.rerun()
    if not choisis:
        st.warning("Aucun fichier coché.")
        return None
    chemins = [p for p in disponibles if p.name in choisis]
    tailles = [p.stat().st_size for p in chemins]
    st.dataframe(pd.DataFrame({"Fichier": [p.name for p in chemins],
                               "Taille (Mo)": [round(t / 1_048_576, 2) for t in tailles]}),
                 hide_index=True)

    feuille = None
    excel = [p for p in chemins if detection.est_excel(p)]
    if excel:
        feuilles = detection.lister_feuilles(excel[0])
        options = feuilles + ([TOUTES] if len(feuilles) > 1 else [])
        choix = st.selectbox("Feuille des classeurs Excel", options)
        feuille = "toutes" if choix == TOUTES else choix
    try:
        df, meta = _apercu(str(chemins[0]), tailles[0], feuille)
        ecarts = detection.ecarts_entre_fichiers(
            _colonnes_fichiers(tuple(map(str, chemins)), tuple(tailles), feuille))
    except Exception as e:  # fichier illisible : on le dit simplement
        st.error(f"Impossible de lire les fichiers : {e}")
        return None
    for e in ecarts:
        st.error(e)
    if ecarts:
        st.write("Décoche les fichiers qui n'ont pas la même structure, ou importe-les comme une autre "
                 "entreprise.")
        return None
    st.write(f"Aperçu de « {chemins[0].name} » : {len(df.columns)} colonnes. Les 5 premières lignes :")
    st.dataframe(df.head(5), hide_index=True)
    return {"nom": nom, "chemins": chemins, "tailles": tailles, "feuille": feuille, "df": df,
            "meta": meta, "cle": f"{cle_liste}_{'|'.join(choisis)}_{feuille}"}


def _etape_correspondance(ctx, titre="2. Correspondance des champs", source="du fichier"):
    st.header(titre)
    st.write(f"Pour chaque champ du dictionnaire, choisis la colonne {source} qui lui correspond. "
             "Les propositions viennent de la détection automatique : vérifie surtout celles marquées "
             "« probable » ou « à vérifier ».")
    df = ctx["df"]
    suggestions = detection.detecter_correspondance(list(df.columns))
    options = [AUCUNE] + list(df.columns)
    choix = {}
    for titre, champs in SECTIONS:
        st.subheader(titre)
        for champ in champs:
            info = CHAMPS[champ]
            sug = suggestions.get(champ)
            defaut = options.index(sug[0]) if sug else 0
            g, d = st.columns([2, 3])
            choix[champ] = g.selectbox(info["libelle"], options, index=defaut,
                                       key=f"map_{ctx['cle']}_{champ}")
            note = info["description"]
            if sug and choix[champ] == sug[0]:
                note += f"  \nDétection : **{detection.confiance(sug[1])}**."
            note += f"  \nDébloque : {info['debloque']}."
            if choix[champ] != AUCUNE:
                exemples = df[choix[champ]].dropna().astype(str).unique()[:3]
                note += f"  \nExemples : {', '.join(exemples)}"
            d.caption(note)
    correspondance = {c: col for c, col in choix.items() if col != AUCUNE}

    erreurs = []
    deja = {}
    for champ, col in correspondance.items():
        if col in deja:
            erreurs.append(f"La colonne « {col} » est utilisée pour « {deja[col]} » et « {champ} ».")
        deja[col] = champ
    manquants = [CHAMPS[c]["libelle"] for c in ("id_commande", "id_client", "date_commande")
                 if c not in correspondance]
    if "montant" not in correspondance:
        if not {"quantite", "prix_unitaire"} <= set(correspondance):
            manquants.append("Montant (ou quantité et prix unitaire)")
    if manquants:
        erreurs.append("Champs obligatoires non renseignés : " + ", ".join(manquants) + ".")
    for e in erreurs:
        st.error(e)
    return correspondance, erreurs


def _etape_regles(ctx, correspondance):
    st.header("3. Règles propres à l'entreprise")
    df, meta = ctx["df"], ctx["meta"]
    detecte = detection.detecter_format_date(df[correspondance["date_commande"]]) \
        if "date_commande" in correspondance else None
    format_date = st.text_input(
        "Format des dates de commande (laisser vide pour une lecture automatique)",
        value=detecte or "", key=f"fmt_{ctx['cle']}",
        help="Exemples : %Y-%m-%d  ou  %d/%m/%Y %H:%M. Pour un fichier Excel, les dates sont déjà reconnues.")

    statuts = {}
    if "statut" in correspondance:
        valeurs = _statuts(tuple(map(str, ctx["chemins"])), tuple(ctx["tailles"]), correspondance["statut"],
                           ctx["feuille"], meta.get("encodage"), meta.get("separateur"))
        prop = detection.proposer_statuts(valeurs)
        st.write("Regroupe les statuts de l'entreprise. Les autres valeurs seront considérées « en cours ».")
        a, b = st.columns(2)
        statuts["livree"] = a.multiselect("Statuts « commande livrée »", valeurs, default=prop["livree"],
                                          key=f"stl_{ctx['cle']}")
        statuts["echouee"] = b.multiselect("Statuts « commande échouée »", valeurs, default=prop["echouee"],
                                           key=f"ste_{ctx['cle']}")
        if set(statuts["livree"]) & set(statuts["echouee"]):
            st.error("Un même statut ne peut pas être à la fois livré et échoué.")
    else:
        st.caption("Pas de colonne statut : toutes les commandes seront considérées comme livrées.")
    devise = st.text_input("Devise affichée dans le dashboard (facultatif)", placeholder="€, $, R$...",
                           key=f"dev_{ctx['cle']}")
    return format_date.strip(), statuts, devise.strip()


def _afficher_rapport(r):
    st.subheader("Rapport d'import")
    k = st.columns(4)
    k[0].metric("Lignes lues", f"{r['lignes_lues']:,}".replace(",", " "))
    k[1].metric("Lignes valides", f"{r['lignes_valides']:,}".replace(",", " "), f"{-r['part_rejetee']:.1%}")
    k[2].metric("Commandes", f"{r['commandes']:,}".replace(",", " "))
    k[3].metric("Clients", f"{r['clients']:,}".replace(",", " "))
    st.write(f"Période couverte : du {r['periode'][0]} au {r['periode'][1]}.")
    if len(r.get("fichiers", [])) > 1:
        st.write(f"Fichiers importés : {', '.join(r['fichiers'])}.")
    if r.get("doublons_entre_fichiers"):
        st.info(f"{r['doublons_entre_fichiers']:,} lignes présentes dans plusieurs fichiers "
                "(périodes qui se chevauchent) ont été comptées une seule fois.".replace(",", " "))
    if r.get("montant_calcule"):
        st.write("Le montant a été calculé : quantité × prix unitaire.")
    if r["rejets"]:
        st.write("Lignes rejetées :")
        st.dataframe(pd.DataFrame({"Motif": list(r["rejets"]), "Lignes": list(r["rejets"].values())}),
                     hide_index=True)
    for a in r["alertes"]:
        st.warning(a)
    lignes = []
    for nom, m in r["modules"].items():
        manque = ", ".join(CHAMPS[c]["libelle"] for c in m["champs_manquants"])
        lignes.append({"Module": nom, "État": "actif" if m["actif"] else "désactivé",
                       "Il manque": manque})
    st.write("Analyses disponibles pour cette entreprise :")
    st.dataframe(pd.DataFrame(lignes), hide_index=True)
    if r["taux_renseigne"]:
        with st.expander("Taux de remplissage des champs facultatifs"):
            st.dataframe(pd.DataFrame({"Champ": [CHAMPS[c]["libelle"] for c in r["taux_renseigne"]],
                                       "Rempli à": [f"{v:.0%}" for v in r["taux_renseigne"].values()]}),
                         hide_index=True)


def page_configuration():
    st.title("Configurer une entreprise")
    st.write("Cette page prépare les données d'une nouvelle PME : on lit son fichier, on associe ses "
             "colonnes aux champs standard de la plateforme, puis on importe.")
    ctx = _etape_fichier()
    if ctx is None:
        return
    correspondance, erreurs = _etape_correspondance(ctx)
    if "date_commande" not in correspondance:
        return
    format_date, statuts, devise = _etape_regles(ctx, correspondance)

    st.header("4. Enregistrer et importer")
    fichiers_rel = []
    for p in ctx["chemins"]:
        try:
            fichiers_rel.append(p.relative_to(RACINE).as_posix())
        except ValueError:
            fichiers_rel.append(str(p))
    config = detection.construire_config(ctx["nom"], fichiers_rel, correspondance, ctx["meta"],
                                         format_date or None, statuts, ctx["feuille"], devise)
    with st.expander("Fichier de configuration qui sera enregistré"):
        st.code(detection.config_en_yaml(config), language="yaml")
    if statuts and set(statuts.get("livree", [])) & set(statuts.get("echouee", [])):
        erreurs = erreurs + ["Statuts en conflit."]

    if st.button("Enregistrer la configuration et lancer l'import", type="primary", disabled=bool(erreurs)):
        chemin_config = detection.ecrire_config(config, RACINE / "config")
        try:
            with st.spinner("Import en cours..."):
                _, rapport = importer(str(chemin_config))
            st.session_state["rapport_import"] = (ctx["nom"], rapport)
            st.success(f"Configuration enregistrée dans config/{ctx['nom']}.yaml et données importées "
                       f"dans data/entreprises/{ctx['nom']}/pivot.db.")
        except ErreurImport as e:
            st.session_state.pop("rapport_import", None)
            st.error(f"Import impossible : {e}")
    saved = st.session_state.get("rapport_import")
    if saved and saved[0] == ctx["nom"]:
        _afficher_rapport(saved[1])
