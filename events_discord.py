import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

PAGE = "https://www.givet-jouer.com/event"
ENVOYES = Path("envoyes.json")
FUSEAU = ZoneInfo("Europe/Brussels")

# Tags de jeux reconnus. Un event avec un de ces tags part dans le salon du jeu.
TAGS = [
    "Altered", "Cyberpunk JCC", "Echoes of Astra", "Riftbound TCG",
    "Flesh and Blood", "Lorcana", "Rise", "Star Wars Unlimited",
    "Dice Throne", "Unmatched", "7 Wonders", "Forêt Mixte",
    "Les Aventuriers du Rail", "Duel pour Cardia", "King of Tokyo et Cie",
    "Heat", "Toy Battle",
]

# Badges de catégorie du site -> clé de correspondance (salon #event-à-venir,
# mention du ou des rôles de catégorie).
CATEGORIES = {
    "Jeu de cartes à collectionner": "JCC",
    "Jeu de société": "JDS",
    "Jeu de rôle": "JDR",
}

# Secret WEBHOOKS : tag de jeu, "JCC"/"JDS"/"JDR" ou "Défaut" -> URL du webhook.
# Exemple : {"Rise": "https://discord.com/api/webhooks/...",
#            "JCC": "https://...", "Défaut": "https://..."}
WEBHOOKS = json.loads(os.environ["WEBHOOKS"])

# Secret ROLES (optionnel) : même clés -> ID du rôle Discord à mentionner.
# Exemple : {"Rise": "123456789012345678", "JDS": "987654321098765432"}
# Les rôles peuvent rester non mentionnables par les membres : un webhook
# créé par un utilisateur peut quand même les mentionner.
ROLES = json.loads(os.environ.get("ROLES", "{}"))

JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet",
        "août", "septembre", "octobre", "novembre", "décembre"]


def formater_date(iso):
    """'2027-01-02T09:00:00' (UTC sur le site) -> 'samedi 2 janvier à 10h00'."""
    try:
        debut = datetime.fromisoformat(iso).replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None
    local = debut.astimezone(FUSEAU)
    return (f"{JOURS[local.weekday()]} {local.day} {MOIS[local.month - 1]} "
            f"à {local.hour}h{local.minute:02d}")


def lire_events():
    events = {}
    for numero in range(1, 11):
        url_page = PAGE if numero == 1 else f"{PAGE}/page/{numero}"
        reponse = requests.get(
            url_page,
            headers={"User-Agent": "events-discord/1.0 (+https://github.com/DeHouse54/events-discord)"},
            timeout=15,
        )
        if numero > 1 and reponse.status_code == 404:
            break
        reponse.raise_for_status()
        soupe = BeautifulSoup(reponse.text, "html.parser")
        nouveaux = 0
        for lien in soupe.select('a[href*="/event/"]'):
            url = urljoin(PAGE, lien["href"]).split("?")[0]
            if not url.endswith("/register") or url in events:
                continue
            events[url] = extraire_carte(lien)
            nouveaux += 1
        if nouveaux == 0:
            break
    return events


def texte(element):
    return " ".join(element.get_text(" ").split()) if element else ""


def extraire_carte(lien):
    badges = [texte(b) for b in lien.select(".badge")]
    meta_date = lien.select_one('meta[itemprop="startDate"]')
    return {
        "badges": badges,
        "titre": texte(lien.select_one('[itemprop="name"]')),
        "description": texte(lien.select_one('[itemprop="description"]')),
        "lieu": texte(lien.select_one('[itemprop="location"]')).replace(" ,", ","),
        "date": formater_date(meta_date["content"]) if meta_date else None,
        "texte": " ".join(lien.get_text(" ").split()),
    }


def trouver_tag(texte_carte):
    # Le tag qui apparaît le premier dans le texte (le badge), pas dans la liste.
    trouves = []
    for tag in TAGS:
        m = re.search(rf"(?<!\w){re.escape(tag)}(?!\w)", texte_carte)
        if m:
            trouves.append((m.start(), tag))
    return min(trouves)[1] if trouves else None


def router(carte):
    """Retourne (clé webhook, [clés rôles à mentionner]).

    1. Tag de jeu reconnu -> salon du jeu, rôle du jeu.
    2. Sinon -> #event-à-venir (clé "Défaut" pour le webhook),
       mention des rôles de catégorie (JCC/JDS/JDR) selon les badges.
    """
    tag = trouver_tag(carte["texte"])
    if tag and isinstance(WEBHOOKS.get(tag), str) and WEBHOOKS[tag].strip():
        return tag, [tag]
    categories = [CATEGORIES[b] for b in carte["badges"] if b in CATEGORIES]
    return "Défaut", categories


def construire_message(carte, url, roles_a_mentionner):
    mentions = " ".join(
        f"<@&{ROLES[cle]}>" for cle in roles_a_mentionner if ROLES.get(cle)
    )
    lignes = [f"Bep Boop Bep Boop : {mentions + ' ' if mentions else ''}📅 Nouvel event détecté !"]
    if carte["titre"]:
        lignes.append(f"**{carte['titre']}**")
    details = []
    if carte["date"]:
        details.append(f"🗓️ {carte['date']}")
    if carte["lieu"]:
        details.append(f"📍 {carte['lieu']}")
    if details:
        lignes.append(" · ".join(details))
    if carte["description"]:
        lignes.append(carte["description"])
    lignes.append(f"Inscription et renseignements : {url}")
    return "\n".join(lignes)


def envoyer(webhook, contenu, roles_a_mentionner):
    if not isinstance(webhook, str) or not webhook.strip():
        raise ValueError("URL de webhook vide : aucun envoi effectué.")
    webhook = webhook.strip()
    ids_roles = [str(ROLES[cle]) for cle in roles_a_mentionner if ROLES.get(cle)]
    # "parse" et "roles" sont mutuellement exclusifs chez Discord :
    # soit on autorise uniquement les rôles visés, soit on bloque tout.
    allowed = {"roles": ids_roles} if ids_roles else {"parse": []}
    for debut in range(0, len(contenu), 1900):
        morceau = contenu[debut:debut + 1900]
        while True:
            r = requests.post(
                webhook,
                json={"content": morceau, "allowed_mentions": allowed},
                timeout=15,
            )
            if r.status_code == 429:  # Discord demande d'attendre
                time.sleep(r.json().get("retry_after", 5))
                continue
            r.raise_for_status()
            break


def main():
    if not isinstance(WEBHOOKS, dict) or not any(
        isinstance(url, str) and url.strip() for url in WEBHOOKS.values()
    ):
        raise ValueError(
            "WEBHOOKS est vide ou mal formé : aucun envoi, "
            "aucun événement marqué comme envoyé."
        )
    envoyes = set(json.loads(ENVOYES.read_text())) if ENVOYES.exists() else set()
    events = lire_events()
    if not events:
        raise SystemExit("Aucun event trouvé : la page a peut-être changé.")
    echecs = []
    for url, carte in events.items():
        if url in envoyes:
            continue
        cle_webhook, roles = router(carte)
        webhook = WEBHOOKS.get(cle_webhook)
        if not isinstance(webhook, str) or not webhook.strip():
            print(f"Avertissement : pas de webhook pour « {cle_webhook} » ({url}), event ignoré.")
            continue
        contenu = construire_message(carte, url, roles)
        try:
            envoyer(webhook, contenu, roles)
        except requests.RequestException as erreur:
            print(f"Avertissement : échec d'envoi pour {cle_webhook} ({url}) : {erreur}")
            echecs.append(url)
            continue
        envoyes.add(url)
        ENVOYES.write_text(json.dumps(sorted(envoyes), indent=2))
        time.sleep(1)
    if echecs:
        raise RuntimeError(
            f"{len(echecs)} envoi(s) en échec ; les envois réussis sont déjà "
            "sauvegardés, les échecs seront retentés au prochain run."
        )


if __name__ == "__main__":
    main()
