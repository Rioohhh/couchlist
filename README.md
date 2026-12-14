# IPTV-tracker

Zelfgehoste catalogus-tracker voor Xtream-IPTV-abonnementen, met een eigen Xtream-uitvoer voor **TiviMate** (of elke andere Xtream-speler).
Hij controleert elke paar uur wat er nieuw is of verdwenen is, laat je zoeken/filteren, houdt per profiel bij wat je zag en
toont op je tv extra categorieën zoals *Nieuw*, *Mijn lijst*, *Aanbevolen*, *Nieuwe afleveringen* en *Verder kijken*.

- Meerdere abonnementen en meerdere profielen (zonder login: gewoon kiezen wie er kijkt; in TiviMate één afspeellijst per profiel)
- Past op de verbindingslimiet: de tracker houdt nooit een stream open (afspelen = redirect naar je provider) en haalt de lijst alleen op als er een lijn vrij is
- TMDB-verrijking (jaar, poster, beoordeling), taalvolgorde (NL bovenaan), categorieën verbergen, zoeklijst met alarm (WhatsApp/Telegram/ntfy/webhook)
- Uitbreidingen in `features/` (zie `features/README.md`)

## Starten (Docker)

```
git clone <adres van deze repository> iptv-tracker
cd iptv-tracker
docker compose up -d --build
```

Vereist Docker met Compose 2.24 of nieuwer. De gegevens komen in `./data`.

## Eerste installatie

Open `http://<server>:8120`. Bij een verse installatie verschijnt vanzelf een setupscherm:

1. taal (Nederlands of Engels);
2. je abonnement (server, gebruikersnaam, wachtwoord), met een knop om de verbinding te testen;
3. naam van het eerste profiel, een wachtwoord voor de tv-app en eventueel een toegangscode voor de webpagina;
4. optioneel een TMDB-sleutel.

Daarna zie je wat je in de tv-app invult: *playlist toevoegen → Xtream Codes* → server `http://<server>:8120`,
met de getoonde gebruikersnaam en het wachtwoord. Meer abonnementen, profielen en meldingen stel je in bij **Instellingen**.
Een `.env`-bestand is niet nodig; `.env.example` laat zien wat je daarmee kunt vastzetten.

## Bijwerken

```
git pull
docker compose up -d --build
```

## Menu en pincode

Het menu heeft vier onderdelen: **Ontdekken**, **Mijn kijken**, **Gids** en **Beheer**. Op Beheer kun je een pincode zetten
(Beheer → Pincode instellen). Die houdt huisgenoten uit de instellingen; het is geen beveiliging tegen aanvallers.
Pincode vergeten? Verwijder hem op de server:

```
docker exec iptv-tracker python -c "import sqlite3;c=sqlite3.connect('/data/tracker.db');c.execute(\"delete from meta where k='beheer_pin'\");c.commit()"
```

## Belangrijk

- De webpagina heeft standaard **geen login** (de toegangscode is optioneel). Doe de eerste installatie meteen na het starten en zet de tracker nooit open op internet.
  Provider-wachtwoorden staan in de database (`data/tracker.db`); bescherm die map.
- Gebruik dit alleen met abonnementen waarvoor je zelf gebruiksrecht hebt. Dit project levert geen content.
- Dit product gebruikt de TMDB-API maar wordt niet ondersteund of gecertificeerd door TMDB.
- Licentie: MIT.

## Ontwikkeling

`python -m venv .venv && .venv/bin/pip install -r requirements.txt`, daarna `DATA_DIR=./data python app.py`.
`tools/mock_xtream.py` is een nagebootste provider voor tests.
