"""Noms lisibles : codes de régions et catégories de produits connus.

Un référentiel n'est appliqué automatiquement que si presque toutes les valeurs du fichier de
l'entreprise s'y trouvent (par exemple les 27 codes d'États du Brésil). Une entreprise peut aussi
fournir ses propres noms dans son fichier de configuration :
    noms_regions: {"29": "Finistère", "35": "Ille-et-Vilaine"}
    noms_categories: {"cat_01": "Chaussures"}
"""
import re

SEUIL_COUVERTURE = 0.9  # part des valeurs distinctes qui doit figurer dans le référentiel

REGIONS_BRESIL = {
    "AC": "Acre", "AL": "Alagoas", "AP": "Amapá", "AM": "Amazonas", "BA": "Bahia", "CE": "Ceará",
    "DF": "District fédéral", "ES": "Espírito Santo", "GO": "Goiás", "MA": "Maranhão",
    "MT": "Mato Grosso", "MS": "Mato Grosso do Sul", "MG": "Minas Gerais", "PA": "Pará",
    "PB": "Paraíba", "PR": "Paraná", "PE": "Pernambuco", "PI": "Piauí", "RJ": "Rio de Janeiro",
    "RN": "Rio Grande do Norte", "RS": "Rio Grande do Sul", "RO": "Rondônia", "RR": "Roraima",
    "SC": "Santa Catarina", "SP": "São Paulo", "SE": "Sergipe", "TO": "Tocantins",
}

CATEGORIES_OLIST = {
    "agro_industry_and_commerce": "Agro-industrie et commerce", "air_conditioning": "Climatisation",
    "art": "Art", "arts_and_craftmanship": "Artisanat", "audio": "Audio", "auto": "Automobile",
    "baby": "Bébé", "bed_bath_table": "Linge de maison", "books_general_interest": "Livres (grand public)",
    "books_imported": "Livres importés", "books_technical": "Livres techniques",
    "cds_dvds_musicals": "CD, DVD et comédies musicales", "christmas_supplies": "Articles de Noël",
    "cine_photo": "Cinéma et photo", "computers": "Ordinateurs",
    "computers_accessories": "Accessoires informatiques",
    "construction_tools_construction": "Outils de construction",
    "construction_tools_lights": "Éclairage de chantier", "construction_tools_safety": "Sécurité de chantier",
    "consoles_games": "Consoles et jeux vidéo", "cool_stuff": "Objets originaux",
    "costruction_tools_garden": "Outils de jardin", "costruction_tools_tools": "Outillage",
    "diapers_and_hygiene": "Couches et hygiène", "drinks": "Boissons", "dvds_blu_ray": "DVD et Blu-ray",
    "electronics": "Électronique", "fashion_bags_accessories": "Sacs et accessoires de mode",
    "fashion_childrens_clothes": "Vêtements enfant", "fashion_male_clothing": "Vêtements homme",
    "fashion_shoes": "Chaussures", "fashion_sport": "Mode sportive",
    "fashion_underwear_beach": "Sous-vêtements et plage", "fixed_telephony": "Téléphonie fixe",
    "flowers": "Fleurs", "food": "Alimentation", "food_drink": "Alimentation et boissons",
    "furniture_bedroom": "Mobilier de chambre", "furniture_decor": "Mobilier et décoration",
    "furniture_living_room": "Mobilier de salon", "furniture_mattress_and_upholstery": "Matelas et tapisserie",
    "garden_tools": "Jardin", "health_beauty": "Santé et beauté", "home_appliances": "Électroménager",
    "home_appliances_2": "Électroménager (2)", "home_comfort_2": "Confort de la maison (2)",
    "home_confort": "Confort de la maison", "home_construction": "Construction et rénovation",
    "housewares": "Articles ménagers", "industry_commerce_and_business": "Industrie, commerce et entreprise",
    "kitchen_dining_laundry_garden_furniture": "Cuisine, repas, buanderie et jardin",
    "la_cuisine": "Cuisine", "luggage_accessories": "Bagagerie", "market_place": "Place de marché",
    "music": "Musique", "musical_instruments": "Instruments de musique", "office_furniture": "Mobilier de bureau",
    "party_supplies": "Articles de fête", "perfumery": "Parfumerie", "pet_shop": "Animalerie",
    "security_and_services": "Sécurité et services", "signaling_and_security": "Signalisation et sécurité",
    "small_appliances": "Petit électroménager",
    "small_appliances_home_oven_and_coffee": "Fours et machines à café", "sports_leisure": "Sports et loisirs",
    "stationery": "Papeterie", "tablets_printing_image": "Tablettes, impression et image",
    "telephony": "Téléphonie", "toys": "Jouets", "watches_gifts": "Montres et cadeaux",
}

REFERENTIELS = {"regions": {"bresil": REGIONS_BRESIL}, "categories": {"olist": CATEGORIES_OLIST}}


def joli(texte):
    """Rend lisible un nom technique : 'bed_bath_table' -> 'Bed bath table'."""
    texte = re.sub(r"[_\s]+", " ", str(texte)).strip()
    return texte[:1].upper() + texte[1:]


def table_de_noms(valeurs, type_nom, personnalises=None):
    """Table de correspondance code -> nom lisible à appliquer à ces valeurs, ou {} s'il n'y en a pas.

    1. Les noms fournis dans la configuration de l'entreprise (dictionnaire) passent en premier.
    2. Sinon, un référentiel connu est utilisé si au moins 90 % des valeurs distinctes y figurent.
    """
    if isinstance(personnalises, dict) and personnalises:
        return {str(k): str(v) for k, v in personnalises.items()}
    distinctes = {str(v) for v in valeurs if v is not None and str(v) != "nan"} - {"inconnue"}
    if not distinctes:
        return {}
    for table in REFERENTIELS[type_nom].values():
        if len(distinctes & set(table)) / len(distinctes) >= SEUIL_COUVERTURE:
            return table
    return {}


def nommer(serie, type_nom, personnalises=None, mettre_en_forme=False):
    """Remplace les codes d'une colonne par des noms lisibles. Les valeurs inconnues sont conservées
    (mises en forme si mettre_en_forme=True, utile pour les noms techniques de catégories)."""
    table = table_de_noms(serie.dropna().unique(), type_nom, personnalises)
    if not table:
        if not mettre_en_forme:
            return serie
        return serie.astype("object").map(lambda v: v if v is None or v != v else
                                          "Non classé" if str(v).lower() == "inconnue" else joli(v))
    def convertir(v):
        if v is None or v != v:
            return v
        if mettre_en_forme and str(v).lower() == "inconnue":
            return "Non classé"
        return table.get(str(v), joli(v) if mettre_en_forme else v)

    return serie.astype("object").map(convertir)