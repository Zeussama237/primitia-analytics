"""Prévision du chiffre d'affaires et repérage des catégories porteuses.

Principe : plusieurs méthodes simples sont mises en concurrence ; chacune est testée sur le passé
(« backtest » : on cache les derniers mois, on les prévoit, on compare à la réalité) et la plus fiable
est retenue. Le résultat dit toujours quelle méthode a été choisie et avec quelle erreur.

Méthodes :
- moyenne     : moyenne des 3 derniers mois, prolongée (référence de base) ;
- tendance    : droite ajustée sur les 12 derniers mois ;
- saisonnière : même mois de l'an dernier, corrigé de la croissance annuelle (24 mois minimum) ;
- tendance + saisonnalité : tendance en échelle logarithmique plus profil mensuel (24 mois minimum).

Ces méthodes ne connaissent ni les promotions, ni la concurrence, ni les marges : c'est une
extrapolation statistique de l'historique.
"""
import numpy as np
import pandas as pd

MIN_MOIS = 12
MIN_ENTRAINEMENT = 9
HORIZON_TEST = 3
MAX_ORIGINES = 6
SEUIL_PORTEUSE = 0.20


def serie_mensuelle(dates, valeurs):
    """Somme par mois (mois sans vente = 0). Écarte le dernier mois s'il est incomplet et les mois de
    lancement dont l'activité est inférieure à 10 % de la médiane."""
    s = pd.Series(np.asarray(valeurs, dtype=float), index=pd.DatetimeIndex(dates).to_period("M"))
    s = s.groupby(level=0).sum()
    s = s.reindex(pd.period_range(s.index.min(), s.index.max(), freq="M"), fill_value=0.0)
    dernier = pd.DatetimeIndex(dates).max()
    if dernier.day < dernier.days_in_month - 5 and len(s) > 1:
        s = s.iloc[:-1]
    actifs = s[s > 0]
    if len(actifs):
        seuil = 0.1 * actifs.median()
        debut = s[s >= seuil].index[0]
        s = s[s.index >= debut]
    return s


def _moyenne(y, periodes, h):
    return np.repeat(y[-3:].mean(), h)


def _tendance(y, periodes, h):
    n = min(12, len(y))
    x = np.arange(n)
    pente, ordonnee = np.polyfit(x, y[-n:], 1)
    return ordonnee + pente * np.arange(n, n + h)


def _saisonniere(y, periodes, h):
    recent, avant = y[-12:].sum(), y[-24:-12].sum()
    g = float(np.clip(recent / avant, 0.5, 1.5)) if avant > 0 else 1.0
    return np.array([y[-12 + ((k - 1) % 12)] * g ** (1 + (k - 1) // 12) for k in range(1, h + 1)])


def _tendance_saison(y, periodes, h):
    n = len(y)
    mois = np.array([p.month for p in periodes])
    futurs = np.array([(periodes[-1] + k).month for k in range(1, h + 1)])

    def matrice(t, m):
        dummies = (m[:, None] == np.arange(2, 13)[None, :]).astype(float)
        return np.column_stack([np.ones(len(t)), t, dummies])

    X = matrice(np.arange(n), mois)
    cible = np.log1p(np.maximum(y, 0))
    penalite = np.diag([0, 0] + [1.0] * 11)
    beta = np.linalg.solve(X.T @ X + penalite, X.T @ cible)
    beta[1] = float(np.clip(beta[1], -0.04, 0.04))
    X_fut = matrice(np.arange(n, n + h), futurs)
    return np.expm1(X_fut @ beta)


METHODES = {
    "Moyenne des 3 derniers mois": (_moyenne, 3),
    "Tendance sur 12 mois": (_tendance, MIN_ENTRAINEMENT),
    "Même mois l'an dernier × croissance": (_saisonniere, 24),
    "Tendance + saisonnalité": (_tendance_saison, 24),
}
METHODE_REFERENCE = "Moyenne des 3 derniers mois"


def _prevoir_avec(nom, y, periodes, h):
    f = METHODES[nom][0](np.asarray(y, dtype=float), periodes, h)
    return np.maximum(f, 0.0)


def backtest(serie, horizon=HORIZON_TEST, max_origines=MAX_ORIGINES):
    """Erreur de chaque méthode quand on lui cache les derniers mois.

    Retourne un tableau (methode, erreur, n_tests) et, pour la meilleure, la liste des écarts relatifs.
    L'erreur est le WAPE : somme des écarts absolus divisée par la somme des ventes réelles.
    Une méthode n'est évaluée que si elle a pu être entraînée sur tous les tests retenus.
    """
    y, periodes, n = serie.values, serie.index, len(serie)
    origines = list(range(max(MIN_ENTRAINEMENT, n - horizon - max_origines + 1), n - horizon + 1))
    lignes, ecarts = [], {}
    for nom, (_, minimum) in METHODES.items():
        valides = [o for o in origines if o >= minimum]
        if not origines or len(valides) < len(origines):
            continue
        a_tot, e_tot, rel = 0.0, 0.0, []
        for o in valides:
            f = _prevoir_avec(nom, y[:o], periodes[:o], horizon)
            reel = y[o:o + horizon]
            e_tot += np.abs(f - reel).sum()
            a_tot += reel.sum()
            rel += list((reel - f))
        if a_tot > 0:
            lignes.append({"methode": nom, "erreur": e_tot / a_tot, "n_tests": len(valides)})
            ecarts[nom] = (np.array(rel), a_tot / (len(valides) * horizon))
    return pd.DataFrame(lignes), ecarts


def qualite(erreur):
    return "bonne" if erreur <= 0.15 else "moyenne" if erreur <= 0.30 else "faible"


def prevoir(serie, horizon=6):
    """Prévision du chiffre d'affaires mensuel sur `horizon` mois.

    Retourne un dictionnaire : prevision (mois, valeur, bas, haut), methode, erreur, qualite,
    comparaison (toutes les méthodes testées), avertissements. Retourne None si l'historique est
    trop court.
    """
    if len(serie) < MIN_MOIS:
        return None
    comparaison, ecarts = backtest(serie)
    avertissements = []
    if comparaison.empty:
        return None
    comparaison = comparaison.sort_values("erreur").reset_index(drop=True)
    meilleure = comparaison.loc[0, "methode"]
    erreur = float(comparaison.loc[0, "erreur"])
    y, periodes = serie.values, serie.index
    valeur = _prevoir_avec(meilleure, y, periodes, horizon)

    rel, niveau = ecarts[meilleure]
    sigma = float(np.std(rel)) if len(rel) > 1 else 0.3 * niveau
    k = np.arange(1, horizon + 1)
    demi = 1.28 * sigma * np.clip(np.sqrt(k / HORIZON_TEST), 0.6, 2.5)
    mois = [periodes[-1] + i for i in k]
    prev = pd.DataFrame({"mois": [str(m) for m in mois], "valeur": valeur,
                         "bas": np.maximum(valeur - demi, 0), "haut": valeur + demi})
    if len(serie) < 18:
        avertissements.append("Moins de 18 mois d'historique : la prévision est peu éprouvée.")
    if horizon > 6:
        avertissements.append("Au-delà de 6 mois, l'incertitude augmente nettement.")
    if erreur > 0.30:
        avertissements.append("Les méthodes se trompent beaucoup sur le passé de cette entreprise : "
                              "considérer la prévision comme une simple indication.")
    comparaison["retenue"] = comparaison["methode"] == meilleure
    return {"prevision": prev, "methode": meilleure, "erreur": erreur, "qualite": qualite(erreur),
            "comparaison": comparaison, "avertissements": avertissements}


def previsions_categories(lignes, horizon=6, nombre=15, min_mois=MIN_MOIS):
    """Prévision par catégorie et comparaison avec la croissance de l'ensemble.

    `lignes` doit contenir date_commande, categorie et prix. Seules les catégories qui pèsent le plus
    dans les ventes récentes et qui ont assez d'historique sont analysées.
    Retourne (tableau, croissance_marche) ou (None, None).
    """
    lignes = lignes.dropna(subset=["categorie", "date_commande"])
    lignes = lignes[~lignes["categorie"].astype(str).str.lower().isin(["inconnue", "non classé"])]
    if lignes.empty:
        return None, None
    total = serie_mensuelle(lignes["date_commande"], lignes["prix"])
    if len(total) < MIN_MOIS:
        return None, None
    debut, fin = total.index[0], total.index[-1]
    lignes = lignes[(lignes["date_commande"].dt.to_period("M") >= debut)
                    & (lignes["date_commande"].dt.to_period("M") <= fin)]
    p_total = prevoir(total, horizon)
    if p_total is None:
        return None, None
    recent_total = total.iloc[-horizon:].sum()
    marche = p_total["prevision"]["valeur"].sum() / recent_total - 1 if recent_total > 0 else 0.0

    recentes = lignes[lignes["date_commande"].dt.to_period("M") > fin - 12]
    candidates = recentes.groupby("categorie")["prix"].sum().sort_values(ascending=False).index[:nombre]
    resultats = []
    for cat in candidates:
        sous = lignes[lignes["categorie"] == cat]
        s = sous.groupby(sous["date_commande"].dt.to_period("M"))["prix"].sum() \
            .reindex(pd.period_range(debut, fin, freq="M"), fill_value=0.0)
        if (s > 0).sum() < min_mois:
            continue
        p = prevoir(s, horizon)
        if p is None:
            continue
        recent, prevu = s.iloc[-horizon:].sum(), p["prevision"]["valeur"].sum()
        if recent <= 0:
            continue
        croissance = prevu / recent - 1
        ecart = croissance - marche
        resultats.append({"categorie": cat, "ca_recent": recent, "ca_prevu": prevu,
                          "gain": prevu - recent, "croissance": croissance, "ecart_marche": ecart,
                          "perspective": "porteuse" if ecart >= SEUIL_PORTEUSE else
                          "en recul" if ecart <= -SEUIL_PORTEUSE else "dans le marché",
                          "erreur": p["erreur"]})
    if not resultats:
        return None, None
    return pd.DataFrame(resultats).sort_values("ecart_marche", ascending=False).reset_index(drop=True), marche