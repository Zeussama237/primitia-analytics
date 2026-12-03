"""Assemble les 9 CSV d'Olist en un seul fichier de ventes (une ligne par article)."""
from pathlib import Path

import pandas as pd


def construire_ventes_olist(dossier_raw="data/raw", sortie="data/processed/ventes_olist.csv"):
    raw = Path(dossier_raw)
    commandes = pd.read_csv(raw / "olist_orders_dataset.csv", usecols=[
        "order_id", "customer_id", "order_status", "order_purchase_timestamp",
        "order_delivered_customer_date", "order_estimated_delivery_date"])
    clients = pd.read_csv(raw / "olist_customers_dataset.csv",
                          usecols=["customer_id", "customer_unique_id", "customer_state"])
    articles = pd.read_csv(raw / "olist_order_items_dataset.csv", usecols=[
        "order_id", "order_item_id", "product_id", "price", "freight_value"])
    produits = pd.read_csv(raw / "olist_products_dataset.csv",
                           usecols=["product_id", "product_category_name"])
    trad = pd.read_csv(raw / "product_category_name_translation.csv")
    paiements = pd.read_csv(raw / "olist_order_payments_dataset.csv")
    avis = pd.read_csv(raw / "olist_order_reviews_dataset.csv", usecols=["order_id", "review_score"])

    # Une seule ligne par commande pour les paiements et les avis, sinon les articles seraient dupliqués
    pay = (paiements.sort_values("payment_value", ascending=False)
           .drop_duplicates("order_id")[["order_id", "payment_type"]]
           .merge(paiements.groupby("order_id", as_index=False)["payment_installments"].max(),
                  on="order_id"))
    note = avis.groupby("order_id", as_index=False)["review_score"].mean()
    prod = (produits.merge(trad, on="product_category_name", how="left")
            [["product_id", "product_category_name_english"]]
            .rename(columns={"product_category_name_english": "category"}))

    ventes = (commandes
              .merge(clients, on="customer_id", how="left", validate="many_to_one")
              .merge(articles, on="order_id", how="left", validate="one_to_many")
              .merge(prod, on="product_id", how="left", validate="many_to_one")
              .merge(pay, on="order_id", how="left", validate="many_to_one")
              .merge(note, on="order_id", how="left", validate="many_to_one")
              .drop(columns="customer_id"))

    Path(sortie).parent.mkdir(parents=True, exist_ok=True)
    ventes.to_csv(sortie, index=False)
    return len(ventes)


if __name__ == "__main__":
    print("Lignes écrites :", construire_ventes_olist())