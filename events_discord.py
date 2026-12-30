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
            events[url] = " ".join(lien.get_text(" ").split())
            nouveaux += 1
        if nouveaux == 0:
            break
    return events


def trouver_tag(texte):
    # Le tag qui apparaît le premier dans le texte (le titre), pas dans la liste.
    trouves = []
    for tag in TAGS:
        m = re.search(rf"(?<!\w){re.escape(tag)}(?!\w)", texte)
        if m:
            trouves.append((m.start(), tag))
    return min(trouves)[1] if trouves else None


def envoyer(webhook, contenu):
    if not isinstance(webhook, str) or not webhook.strip():
        raise ValueError("URL de webhook vide : aucun envoi effectué.")
    webhook = webhook.strip()
    for debut in range(0, len(contenu), 1900):
        morceau = contenu[debut:debut + 1900]
        while True:
            r = requests.post(
                webhook,
                json={"content": morceau, "allowed_mentions": {"parse": []}},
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
    for url, texte in events.items():
        if url in envoyes:
            continue
        tag = trouver_tag(texte)
        webhook = WEBHOOKS.get(tag)
        if not isinstance(webhook, str) or not webhook.strip():
            continue  # pas de webhook pour ce jeu (ou tag inconnu)
        date = re.search(r"\S+\s+\d{1,2}\s+\d{1,2}:\d{2}", texte)
        contenu = MESSAGE.format(
            jeu=tag, date=date.group() if date else "(voir la page)", lien=url
        )
        try:
            envoyer(webhook, contenu)
        except requests.RequestException as erreur:
            print(f"Avertissement : échec d'envoi pour {tag} ({url}) : {erreur}")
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
