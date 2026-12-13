"""Connexion à la base de données d'une entreprise (en lecture seule) et lecture de ses ventes.

Principes :
- la plateforme ne fait que LIRE ; la vraie protection est un compte de base de données en lecture seule,
  créé par l'entreprise. Les garde-fous ci-dessous (une seule requête SELECT, pas de mot d'écriture) ne sont
  qu'une seconde ligne de défense ;
- les lignes lues sont déposées dans un stockage intermédiaire propre à l'entreprise (brut.db), puis le schéma
  pivot est reconstruit par le même code que pour un fichier CSV (importer.py) ;
- seules les lignes nouvelles ou modifiées sont relues (import incrémental, grâce à un « repère »).
"""
import re
from decimal import Decimal
from pathlib import Path

import numpy as np
import pandas as pd
from sqlalchemy import DateTime, bindparam, create_engine, inspect, literal_column, select, text
from sqlalchemy.engine import URL

PILOTES = {"postgresql": "postgresql+psycopg2", "mysql": "mysql+pymysql", "mssql": "mssql+pyodbc",
           "sqlite": "sqlite"}
PORTS = {"postgresql": 5432, "mysql": 3306, "mssql": 1433}
ENTETES_SOURCE = ("type", "sgbd", "hote", "port", "base", "utilisateur", "fichier", "schema", "table", "requete",
                  "colonne_repere", "cle", "marge_jours", "lot", "options")
INTERDITS = re.compile(r"\b(insert|update|delete|drop|alter|create|truncate|grant|revoke|merge|exec|execute|"
                       r"call|attach|pragma|into)\b", re.I)
IDENTIFIANT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class ErreurConnexion(Exception):
    """Problème de connexion ou de lecture de la base de l'entreprise."""


class ErreurStockage(Exception):
    """Le stockage intermédiaire n'est pas utilisable (structure de la source modifiée, par exemple)."""


# --------------------------------------------------------------------------- connexion

def url_connexion(source, mot_de_passe=None):
    sgbd = source.get("sgbd")
    if sgbd not in PILOTES:
        raise ErreurConnexion(f"Type de base inconnu : {sgbd!r} (choix : {', '.join(PILOTES)})")
    if sgbd == "sqlite":
        if not source.get("fichier"):
            raise ErreurConnexion("Fichier de base SQLite manquant (clé « fichier »).")
        chemin = Path(source["fichier"]).resolve().as_posix()
        return f"sqlite:///file:{chemin}?mode=ro&uri=true"  # ouvert en lecture seule
    if not source.get("hote") or not source.get("base"):
        raise ErreurConnexion("Hôte et nom de la base obligatoires.")
    query = dict(source.get("options") or {})
    if sgbd == "postgresql":
        query.setdefault("options", "-c default_transaction_read_only=on")  # session en lecture seule
    return URL.create(PILOTES[sgbd], username=source.get("utilisateur"), password=mot_de_passe,
                      host=source["hote"], port=source.get("port") or PORTS[sgbd], database=source["base"],
                      query=query)


def moteur(source, mot_de_passe=None):
    sgbd = source.get("sgbd")
    args = {"connect_timeout": 10} if sgbd in ("postgresql", "mysql") else {"timeout": 10} if sgbd == "mssql" else {}
    return create_engine(url_connexion(source, mot_de_passe), connect_args=args, pool_pre_ping=True)


def nettoyer_message(message, mot_de_passe=None):
    """Message d'erreur sans mot de passe, sur une ligne et de longueur raisonnable."""
    message = str(message)
    if mot_de_passe:
        message = message.replace(mot_de_passe, "***")
    return " ".join(message.split())[:400]


def tester_connexion(engine, mot_de_passe=None):
    """(ok, message) : un SELECT 1 suffit à vérifier l'accès, les identifiants et le réseau."""
    try:
        with engine.connect() as c:
            c.execute(text("SELECT 1"))
        return True, "Connexion réussie."
    except Exception as e:  # noqa: BLE001 - le message est destiné à l'utilisateur
        return False, nettoyer_message(e, mot_de_passe)


# --------------------------------------------------------------------------- découverte des tables

def lister_tables(engine, schema=None):
    insp = inspect(engine)
    return sorted(insp.get_table_names(schema=schema) + insp.get_view_names(schema=schema))


def colonnes_table(engine, table, schema=None):
    """[(nom, type)] des colonnes d'une table, pour proposer la correspondance avec le schéma pivot."""
    return [(c["name"], str(c["type"])) for c in inspect(engine).get_columns(table, schema=schema)]


def verifier_requete(requete):
    """Accepte une seule requête de lecture (SELECT ou WITH). Retourne la requête sans « ; » final."""
    req = str(requete).strip().rstrip(";").strip()
    if not req:
        raise ErreurConnexion("Requête vide.")
    if ";" in req or "--" in req or "/*" in req:
        raise ErreurConnexion("Une seule requête, sans commentaire, est autorisée.")
    if not re.match(r"^(select|with)\b", req, re.I):
        raise ErreurConnexion("La requête doit commencer par SELECT ou WITH.")
    interdit = INTERDITS.search(req)
    if interdit:
        raise ErreurConnexion(f"Mot interdit dans la requête (lecture seule) : {interdit.group(0)}")
    return req


def _base_sql(engine, source):
    """SQL de lecture de la source : la table choisie (vérifiée) ou la requête fournie (vérifiée)."""
    if source.get("requete"):
        return verifier_requete(source["requete"])
    table, schema = source.get("table"), source.get("schema")
    if not table:
        raise ErreurConnexion("Aucune table ni requête n'est choisie pour cette entreprise.")
    if table not in lister_tables(engine, schema):
        raise ErreurConnexion(f"Table introuvable dans la base : {table}")
    p = engine.dialect.identifier_preparer
    return f"SELECT * FROM {p.quote_schema(schema) + '.' if schema else ''}{p.quote(table)}"


# --------------------------------------------------------------------------- lecture

def _normaliser_types(df):
    """Types simples, acceptés par le stockage : dates en texte ISO, décimaux en nombres."""
    df = df.copy()
    for c in df.columns:
        s = df[c]
        if pd.api.types.is_datetime64_any_dtype(s):
            df[c] = s.dt.strftime("%Y-%m-%d %H:%M:%S")
        elif s.dtype == object:
            premier = s.dropna().iloc[0] if s.notna().any() else None
            if isinstance(premier, Decimal):
                df[c] = pd.to_numeric(s.map(lambda v: None if v is None else float(v)))
    return df


def _colonne(df, nom):
    for c in df.columns:
        if str(c).lower() == str(nom).lower():
            return c
    raise ErreurConnexion(f"Colonne « {nom} » absente du résultat de la source.")


def apercu(engine, source, lignes=50):
    """Premières lignes de la source (LIMIT / TOP selon le type de base), pour choisir la correspondance."""
    requete = select(literal_column("*")).select_from(text(f"({_base_sql(engine, source)}) AS t")).limit(lignes)
    try:
        with engine.connect() as c:
            return _normaliser_types(pd.read_sql(requete, c))
    except Exception as e:  # noqa: BLE001
        raise ErreurConnexion(nettoyer_message(e)) from e


def lire(engine, source, repere=None):
    """Lit les ventes de la source. Si un repère est donné, seules les lignes dont la colonne_repere est
    supérieure ou égale au repère (moins une marge de sécurité) sont lues.
    Retourne (tableau, nouveau_repere) ; nouveau_repere est None si aucune colonne de repère n'est définie."""
    sql = f"SELECT * FROM ({_base_sql(engine, source)}) AS t"
    col_repere = source.get("colonne_repere")
    requete, params = None, {}
    if col_repere:
        if not IDENTIFIANT.match(str(col_repere)):
            raise ErreurConnexion(f"Nom de colonne de repère invalide : {col_repere!r}")
        quoted = engine.dialect.identifier_preparer.quote(col_repere)
        if repere is not None:
            valeur = pd.to_datetime(repere["valeur"]).to_pydatetime() if repere["type"] == "date" \
                else float(repere["valeur"])
            if repere["type"] == "date":
                valeur = valeur - pd.Timedelta(days=int(source.get("marge_jours", 1)))
            sql += f" WHERE t.{quoted} >= :repere"
            params["repere"] = valeur
        sql += f" ORDER BY t.{quoted}"
    requete = text(sql)
    if "repere" in params and repere["type"] == "date":
        requete = requete.bindparams(bindparam("repere", type_=DateTime))
    try:
        with engine.connect() as c:
            c = c.execution_options(stream_results=True)  # curseur côté serveur : pas toute la table en mémoire
            morceaux = list(pd.read_sql(requete, c, params=params, chunksize=int(source.get("lot", 50000))))
    except Exception as e:  # noqa: BLE001
        raise ErreurConnexion(nettoyer_message(e)) from e
    if not morceaux:
        return pd.DataFrame(), repere
    df = pd.concat(morceaux, ignore_index=True)
    nouveau = repere
    if col_repere:
        col = _colonne(df, col_repere)
        valeurs = df[col].dropna()
        if len(valeurs):
            if pd.api.types.is_datetime64_any_dtype(valeurs):
                nouveau = {"type": "date", "valeur": valeurs.max().isoformat()}
            elif pd.api.types.is_numeric_dtype(valeurs):
                nouveau = {"type": "nombre", "valeur": float(valeurs.max())}
            else:  # dates sous forme de texte
                dates = pd.to_datetime(valeurs, errors="coerce").dropna()
                if len(dates):
                    nouveau = {"type": "date", "valeur": dates.max().isoformat()}
    return _normaliser_types(df), nouveau


# --------------------------------------------------------------------------- stockage intermédiaire

def _marquer(df):
    """Ajoute _h (empreinte de la ligne) et _n (rang parmi les lignes strictement identiques)."""
    h = pd.util.hash_pandas_object(df.astype(str), index=False).astype("uint64").values.view("int64")
    return df.assign(_h=h, _n=pd.Series(h, index=df.index).groupby(h).cumcount().values)


def _index_cle(df, cle):
    return pd.MultiIndex.from_frame(df[[_colonne(df, c) for c in cle]].astype(str))


def fusionner_lignes(existantes, nouvelles, cle=None):
    """Ajoute les lignes nouvelles au stockage. Retourne (résultat, {"ajoutees": n, "modifiees": m}).

    - avec une clé unique (cle=["id_ligne"]) : une ligne déjà connue est remplacée si elle a changé ;
    - sans clé : une ligne n'est ajoutée que si elle n'est pas déjà là (empreinte + rang, donc deux achats
      strictement identiques restent deux lignes, mais relire la même ligne ne la double pas).
    """
    if nouvelles is None or nouvelles.empty:
        return existantes, {"ajoutees": 0, "modifiees": 0}
    nouvelles = nouvelles.reset_index(drop=True)
    marquees = _marquer(nouvelles)
    if existantes is None or existantes.empty:
        return marquees, {"ajoutees": len(marquees), "modifiees": 0}
    colonnes = [c for c in existantes.columns if c not in ("_h", "_n")]
    if set(colonnes) != set(nouvelles.columns):
        ecart = sorted(set(colonnes) ^ set(nouvelles.columns))
        raise ErreurStockage(f"La structure de la source a changé depuis la dernière synchronisation "
                             f"(colonnes : {ecart}). Relancer une synchronisation complète.")
    marquees = marquees[colonnes + ["_h", "_n"]]
    if cle:
        nouv, exist = _index_cle(marquees, cle), _index_cle(existantes, cle)
        deja = nouv.isin(exist)
        anciennes = pd.Series(existantes["_h"].values, index=exist)
        anciennes = anciennes[~anciennes.index.duplicated()]
        a_comparer = anciennes.reindex(nouv[deja]).values
        modifiees = int((marquees["_h"].values[deja] != a_comparer).sum())
        reste = existantes[~exist.isin(nouv)]
        return pd.concat([reste, marquees], ignore_index=True), \
            {"ajoutees": int((~deja).sum()), "modifiees": modifiees}
    connues = set(zip(existantes["_h"], existantes["_n"]))
    garder = np.array([(h, n) not in connues for h, n in zip(marquees["_h"], marquees["_n"])], dtype=bool)
    return pd.concat([existantes, marquees[garder]], ignore_index=True), \
        {"ajoutees": int(garder.sum()), "modifiees": 0}


def _moteur_stockage(dossier):
    return create_engine(f"sqlite:///{(Path(dossier) / 'brut.db').as_posix()}")


def lire_stockage(dossier):
    """Lignes déjà synchronisées (avec _h et _n), ou None s'il n'y en a pas encore."""
    if not (Path(dossier) / "brut.db").exists():
        return None
    e = _moteur_stockage(dossier)
    try:
        if "lignes" not in inspect(e).get_table_names():
            return None
        return pd.read_sql("SELECT * FROM lignes", e)
    finally:
        e.dispose()  # libère le fichier (important sous Windows)


def ecrire_stockage(dossier, df):
    Path(dossier).mkdir(parents=True, exist_ok=True)
    e = _moteur_stockage(dossier)
    try:
        df.to_sql("lignes", e, if_exists="replace", index=False)
    finally:
        e.dispose()


def lignes_pour_import(dossier):
    """Le tableau brut tel que le lirait importer.py à partir d'un fichier (sans colonnes techniques)."""
    df = lire_stockage(dossier)
    if df is None or df.empty:
        return None
    return df.drop(columns=["_h", "_n"])


# --------------------------------------------------------------------------- configuration

def construire_config_base(nom, source, correspondance, synchronisation=None, format_date=None, statuts=None,
                           devise=None):
    """Configuration d'une entreprise dont les ventes viennent d'une base de données.
    Le mot de passe n'y figure jamais (voir secrets_entreprise.py)."""
    if "mot_de_passe" in source or "password" in source:
        raise ErreurConnexion("Ne jamais mettre le mot de passe dans la configuration.")
    config = {"nom": nom, "source": {"type": "base", **{k: v for k, v in source.items() if k != "type"}}}
    if devise:
        config["devise"] = devise
    config["synchronisation"] = dict(synchronisation or {"frequence": "manuel"})
    if format_date:
        config["format_date"] = format_date
    config["colonnes"] = dict(correspondance)
    if statuts and (statuts.get("livree") or statuts.get("echouee")):
        config["statuts"] = {"livree": list(statuts.get("livree", [])), "echouee": list(statuts.get("echouee", []))}
    return config
