# Dictionnaire de données (schéma pivot, source Olist)

Base : `data/processed/pivot.db` (SQLite). Données sources : Olist Brazilian E-Commerce, 2016-2018.

## Table `commandes` (une ligne par commande, 99 441 lignes)

| Colonne | Type | Description | Origine Olist | Règle de nettoyage |
| --- | --- | --- | --- | --- |
| id_commande | texte | Identifiant unique de la commande | orders.order_id | Aucune (unicité vérifiée) |
| id_client | texte | Identifiant du vrai client | customers.customer_unique_id | Remplace customer_id, qui change à chaque commande |
| statut | texte | Statut d'origine de la commande | orders.order_status | Aucune |
| statut_groupe | texte | livree, echouee ou en_cours | Calculé | delivered = livree ; canceled et unavailable = echouee ; autres statuts = en_cours |
| date_commande | date-heure | Date et heure d'achat | orders.order_purchase_timestamp | Converti en date |
| montant | décimal | Somme des prix des articles, hors frais de port | order_items.price | Somme par commande ; vide pour 775 commandes sans article |
| frais_port | décimal | Somme des frais de port | order_items.freight_value | Somme par commande ; vide pour 775 commandes sans article |
| montant_paye | décimal | Somme des paiements | order_payments.payment_value | Somme par commande ; vide pour 1 commande |
| nb_articles | nombre | Nombre de lignes d'articles | order_items.order_item_id | Comptage par commande ; vide pour 775 commandes |
| date_livraison | date-heure | Date de livraison au client | orders.order_delivered_customer_date | Converti en date ; vide pour 2 965 commandes (dont 2 livrées sans date) |
| date_livraison_estimee | date-heure | Date de livraison promise | orders.order_estimated_delivery_date | Converti en date |
| delai_livraison_j | nombre | Jours entre l'achat et la livraison | Calculé | date_livraison - date_commande, en jours entiers |
| retard_j | nombre | Jours de retard (positif) ou d'avance (négatif) | Calculé | date_livraison - date_livraison_estimee |
| note_avis | décimal | Note de satisfaction de 1 à 5 | order_reviews.review_score | Moyenne par commande ; vide pour 768 commandes sans avis |
| region | texte | État brésilien du client (code à 2 lettres) | customers.customer_state | Aucune |
| mois | texte | Mois de la commande, format AAAA-MM | Calculé | Dérivé de date_commande |

## Table `clients` (une ligne par client, 96 096 lignes)

| Colonne | Type | Description | Origine | Règle de nettoyage |
| --- | --- | --- | --- | --- |
| id_client | texte | Identifiant unique du client | customers.customer_unique_id | Un client peut avoir plusieurs commandes |
| region | texte | État de la dernière commande | customers.customer_state | Valeur de la commande la plus récente (un client peut avoir déménagé) |
| premiere_commande | date-heure | Date de la première commande | Calculé | Minimum de date_commande |
| derniere_commande | date-heure | Date de la dernière commande | Calculé | Maximum de date_commande |

## Table `lignes_commande` (une ligne par article commandé, 112 650 lignes)

| Colonne | Type | Description | Origine | Règle de nettoyage |
| --- | --- | --- | --- | --- |
| id_commande | texte | Commande concernée | order_items.order_id | Aucune |
| id_produit | texte | Produit commandé | order_items.product_id | Aucune |
| prix | décimal | Prix de l'article | order_items.price | Aucune |
| frais_port | décimal | Frais de port de l'article | order_items.freight_value | Aucune |
| categorie | texte | Catégorie du produit, en anglais | products.product_category_name traduit via product_category_name_translation | « inconnue » si la catégorie manque ou n'a pas de traduction |

## Points d'attention
- 3 345 commandes de plus que de clients : certains clients ont commandé plusieurs fois (part à calculer).
- Les commandes `echouee` et `en_cours` sont conservées mais exclues du chiffre d'affaires.
  
## Synthèse de l’exploration 
- Période exploitable : janvier 2017 à août 2018, avec un pic en novembre 2017.
- Comportement typique : une commande d’un seul article (90 %), passée une seule fois (96,9 % des clients).
- Montant : médiane 86,6 R$, très asymétrique, pics aux prix psychologiques.
- Concentration : São Paulo représente 42 % des commandes, avec les meilleurs délais.
- Catégories : 72, aucune dominante, des prix moyens très différents.
- Satisfaction : 59 % de notes 5, environ 13 % de notes 1 ou 2, note moyenne de 2,3 en cas de retard contre 4,3 sinon.