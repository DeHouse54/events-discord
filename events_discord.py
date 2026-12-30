import json
import os
import re
import time
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

PAGE = "https://www.givet-jouer.com/event"
ENVOYES = Path("envoyes.json")

# Ton message. {jeu}, {date} et {lien} sont remplacés automatiquement.
# \n = retour à la ligne.
MESSAGE = "Bep Boop Bep Boop : 📅 Nouvel event détecté sur **{jeu}** le {date} !\nInscription et renseignements disponibles ici : {lien}"

# Tags reconnus. Un event n'est envoyé que si son jeu a un webhook.
TAGS = [
    "Altered", "Cyberpunk JCC", "Echoes of Astra", "Riftbound TCG",
    "Flesh and Blood", "Lorcana", "Rise", "Star Wars Unlimited",
    "Dice Throne", "Unmatched", "7 Wonders", "Forêt Mixte",
    "Les Aventuriers du Rail", "Duel pour Cardia", "King of Tokyo et Cie",
    "Heat", "Toy Battle",
]

# Exemple : {"Rise": "https://discord.com/api/webhooks/...", "Lorcana": "https://..."}
WEBHOOKS = json.loads(os.environ["WEBHOOKS"])


def lire_events():
    events = {}
    for numero in range(1, 11):
        url_page = PAGE if numero == 1 else f"{PAGE}/page/{numero}"
        reponse = requests.get(url_page, timeout=30)
        if numero > 1 and reponse.status_code == 404:
            break
        reponse.raise_for_status()
        soupe = BeautifulSoup(reponse.text, "html.parser")
        nouveaux = 0
        for lien in soupe.select('a[href*="/event/"]'):
            url = urljoin(PAGE, lien["href"]).split("?")[0]
            if not url.endswith("/register") or url in events:
                continue
            events[url] = " ".join(lien.get_text(" ").split())
            nouveaux += 1
        if nouveaux == 0:
            break
    return events


def trouver_tag(texte):
    # Les tags sont affichés avant le titre : on garde le premier rencontré.
    trouves = []
    for tag in TAGS:
        m = re.search(rf"(?<!\w){re.escape(tag)}(?!\w)", texte)
        if m:
            trouves.append((m.start(), tag))
    return min(trouves)[1] if trouves else None


def envoyer(webhook, contenu):
    while True:
        r = requests.post(webhook, json={"content": contenu}, timeout=30)
        if r.status_code != 429:  # 429 = trop de messages, on patiente
            r.raise_for_status()
            return
        time.sleep(r.json().get("retry_after", 5))


def main():
    envoyes = set(json.loads(ENVOYES.read_text())) if ENVOYES.exists() else set()
    events = lire_events()
    if not events:
        raise SystemExit("Aucun event trouvé : la page a peut-être changé.")

    for url, texte in events.items():
        if url in envoyes:
            continue
        tag = trouver_tag(texte)
        webhook = WEBHOOKS.get(tag)
        if not webhook:
            continue  # pas de webhook : on ne fait rien
        date = re.search(r"\S+\s+\d{1,2}\s+\d{1,2}:\d{2}", texte)
        contenu = MESSAGE.format(
            jeu=tag, date=date.group() if date else "(voir la page)", lien=url
        )
        envoyer(webhook, contenu)
        envoyes.add(url)
        ENVOYES.write_text(json.dumps(sorted(envoyes), indent=2))
        time.sleep(1)


if __name__ == "__main__":
    main()
