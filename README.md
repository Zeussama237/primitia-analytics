# Primitia

Plateforme décisionnelle et prédictive pour la valorisation des données commerciales des PME
(commerce, distribution, e-commerce). Projet de stage – CESI École d'Ingénieurs Saint-Nazaire, FISE A3.

Cas de démonstration : jeu de données public **Olist** (e-commerce brésilien, 2016-2018).

## Ce que fait le projet

- **Schéma pivot** : toute source de ventes est ramenée à quatre tables communes (`commandes`, `clients`, `lignes_commande`, `paiements`) dans une base SQLite.
- **Import générique** (`src/ingestion/`) : détection automatique des colonnes, formats de date et statuts ; import d'un ou plusieurs fichiers CSV/Excel ; rejets comptés et alertes.
- **Analyses** (notebooks 04 à 06) : segmentation client (achat / expérience de livraison), score de risque d'insatisfaction, tendances par catégorie.
- **Prévision** (`src/prevision.py`) : quatre méthodes en concurrence, choisies par backtest, avec fourchette à 80 %.
- **Tableau de bord Streamlit** (`app/`) : pages adaptées aux données disponibles, rôles développeur / entreprise, identité visuelle par entreprise.

## Organisation

| Dossier | Contenu |
|---|---|
| `notebooks/` | Exploration et production des tables d'analyses (01 à 06) |
| `src/` | Code réutilisable : import, prévision, comptes, marque |
| `app/` | Application Streamlit |
| `config/` | Fichiers de configuration (un `.yaml` par entreprise) |
| `tests/` | Tests pytest |
| `docs/` | Dictionnaire de données, rapport technique |
| `data/` | Données (non versionnées) |

## Installation

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Placer les 9 CSV Olist dans `data/raw/`, puis exécuter les notebooks 02 à 06 dans l'ordre pour créer `data/processed/pivot.db`.

## Lancer

```powershell
python -m src.auth creer        # créer un compte développeur
streamlit run app\app.py        # lancer l'application
python -m pytest -q             # lancer les tests
```

## Limites connues

- La segmentation, le scoring et les tendances sont encore dans les notebooks (propres à Olist).
- Test de généralité sur Online Retail II à faire ; jointures multi-tables non implémentées.
- Authentification de niveau prototype (pas de HTTPS ni de double authentification).
