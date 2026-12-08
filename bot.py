import json
import os
import random
import time
import requests

try:
    from curl_cffi import requests as vinted_requests
    USE_CFFI = True
except ImportError:
    vinted_requests = requests
    USE_CFFI = False

# ==========================================
# TES RECHERCHES VINTED (modifie ici)
# ==========================================
SEARCHES = [
    {
        "name": "billie eilish",
        "query": "Billie eilish",
        "max_price": None,
        "excluded": [],
    },
    {
        "name": "What was i made for",
        "query": "What was i made for",
        "max_price": None,
        "catalog_ids":3041,
        "excluded": [],
    },
   {
        "name": "Party favor",
        "query": "Party favor",
        "max_price": None,
        "catalog_ids":3041,
        "excluded": [],
    },
    # Copie-colle un bloc {...}, ci-dessus pour ajouter d'autres recherches
]

WEBHOOK_URL = os.environ.get("DISCORD_WEBHOOK_URL", "")
SEEN_FILE = "seen_ids.json"
MAX_SEEN_IDS = 2000

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "fr-FR,fr;q=0.9,en-US;q=0.8,en;q=0.7",
    "Referer": "https://www.vinted.fr/",
}


def load_seen_ids():
    if not os.path.exists(SEEN_FILE):
        return [], True
    try:
        with open(SEEN_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return (data if isinstance(data, list) else []), False
    except Exception:
        return [], False


def save_seen_ids(seen_ids):
    trimmed = seen_ids[-MAX_SEEN_IDS:]
    with open(SEEN_FILE, "w", encoding="utf-8") as f:
        json.dump(trimmed, f, indent=2)


def create_vinted_session():
    session = (
        vinted_requests.Session(impersonate="chrome")
        if USE_CFFI
        else vinted_requests.Session()
    )
    session.headers.update(HEADERS)
    try:
        resp = session.get("https://www.vinted.fr/", timeout=15)
        if resp.status_code != 200:
            print(f"[Info] Accueil Vinted a répondu {resp.status_code}")
    except Exception as e:
        print(f"[Erreur] Impossible de joindre Vinted : {e}")
    return session


def fetch_items(session, search):
    params = {
        "search_text": search["query"],
        "order": "newest_first",
        "per_page": 20,
        "currency": "EUR",
    }
    if search.get("max_price") is not None:
        params["price_to"] = search["max_price"]

    url = "https://www.vinted.fr/api/v2/catalog/items"
    try:
        resp = session.get(url, params=params, timeout=15)
        if resp.status_code in (401, 403):
            print(f"[Info] Rafraîchissement des cookies ({resp.status_code})...")
            session.get("https://www.vinted.fr/", timeout=15)
            time.sleep(2.0)
            resp = session.get(url, params=params, timeout=15)

        if resp.status_code != 200:
            print(f"[Alerte] Statut {resp.status_code} pour '{search['name']}'")
            return []

        return resp.json().get("items", [])
    except Exception as e:
        print(f"[Erreur] Requête échouée pour '{search['name']}' : {e}")
        return []


def format_price(item):
    price_data = item.get("price")
    if isinstance(price_data, dict):
        amount = price_data.get("amount", "?")
        currency = price_data.get("currency_code", "EUR")
        symbol = "€" if currency == "EUR" else currency
        return f"{amount} {symbol}"
    return f"{price_data} €" if price_data is not None else "Prix inconnu"


def build_item_url(item):
    raw_url = item.get("url", "")
    if raw_url.startswith("http"):
        return raw_url
    if raw_url.startswith("/"):
        return f"https://www.vinted.fr{raw_url}"
    return f"https://www.vinted.fr/items/{item.get('id')}"


def is_excluded(item, excluded_words):
    if not excluded_words:
        return False
    text = f"{item.get('title', '')} {item.get('brand_title', '')}".lower()
    return any(word.lower() in text for word in excluded_words)


def send_discord_alert(item, search_name):
    if not WEBHOOK_URL:
        print("[Erreur] Secret DISCORD_WEBHOOK_URL manquant.")
        return

    photo = item.get("photo") or {}
    photo_url = photo.get("full_size_url") or photo.get("url")

    embed = {
        "title": item.get("title") or "Nouvelle annonce Vinted",
        "url": build_item_url(item),
        "color": 0x007782,
        "fields": [
            {"name": "Prix", "value": f"**{format_price(item)}**", "inline": True},
            {"name": "Taille", "value": item.get("size_title") or "Non précisée", "inline": True},
            {"name": "Marque", "value": item.get("brand_title") or "Non précisée", "inline": True},
            {"name": "Recherche", "value": search_name, "inline": False},
        ],
        "footer": {"text": "Vinted • Clique sur le titre pour ouvrir dans l'appli"},
    }
    if photo_url:
        embed["image"] = {"url": photo_url}

    try:
        resp = requests.post(WEBHOOK_URL, json={"embeds": [embed]}, timeout=10)
        if resp.status_code == 429:
            retry_after = float(resp.json().get("retry_after", 2)) + 0.5
            time.sleep(retry_after)
            requests.post(WEBHOOK_URL, json={"embeds": [embed]}, timeout=10)
        elif resp.status_code not in (200, 204):
            print(f"[Erreur Discord] {resp.status_code} : {resp.text}")
    except Exception as e:
        print(f"[Erreur Discord] {e}")


def main():
    if not WEBHOOK_URL:
        print("[Erreur] La variable DISCORD_WEBHOOK_URL est vide.")
        return

    seen_ids, is_first_run = load_seen_ids()
    seen_set = set(seen_ids)
    session = create_vinted_session()

    print(f"Exécution lancée (mode {'curl_cffi' if USE_CFFI else 'requests'}).")

    updated = False
    new_items_count = 0

    for index, search in enumerate(SEARCHES):
        if index > 0:
            time.sleep(random.uniform(1.5, 3.0))

        items = fetch_items(session, search)
        for item in reversed(items):
            item_id = item.get("id")
            if not item_id or item_id in seen_set:
                continue

            seen_set.add(item_id)
            seen_ids.append(item_id)
            updated = True

            if is_excluded(item, search.get("excluded", [])):
                continue

            if not is_first_run:
                send_discord_alert(item, search["name"])
                new_items_count += 1
                time.sleep(0.8)

    if updated or is_first_run:
        save_seen_ids(seen_ids)

    if is_first_run:
        print(f"Initialisation terminée : {len(seen_ids)} annonces déjà en ligne mémorisées.")
    else:
        print(f"Terminé : {new_items_count} nouvelle(s) annonce(s) envoyée(s) sur Discord.")


if __name__ == "__main__":
    main()
