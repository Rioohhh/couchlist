# Couchlist

A self-hosted watchlist and catalogue tracker for Xtream subscriptions, with its own Xtream output for any Xtream player.

It checks your provider every few hours, shows what is new or gone, keeps track of what each profile has watched, and gives your TV app a tidied-up list with extra categories such as *New*, *My list*, *Recommended*, *New episodes* and *Continue watching*.

The web interface is available in Dutch and English. Category names in the TV app, the programme guide texts and notifications follow one server-wide setting: it is taken from the language you pick during setup and can be changed under **Manage → Settings**. Dutch is the source language.

![Catalogue](docs/screenshots/browse.png)

| Details and episodes | On a phone |
|---|---|
| ![Series details](docs/screenshots/details.png) | <img src="docs/screenshots/phone.png" width="260" alt="Continue watching on a phone"> |

*All titles and posters in the screenshots are made up.*

## Features

- **Discover:** everything recently added, search and filters by language, category, genre, year and status, recommendations per viewer. Each title has a link to its TMDB page (opened without a referrer).
- **My watching:** continue watching, upcoming episodes of the series you follow, your own playlists (also shown as categories on the TV), and search alerts for titles that are not there yet.
- **Guide:** live TV channels and programme guide.
- **Manage:** subscriptions, profiles, hidden categories, age limits, notifications (WhatsApp, Telegram, ntfy, webhook), Trakt, Home Assistant and backups. Can be locked with a PIN.
- **Phone app:** a mobile web app at `/app` (Now, Discover, New, Lists, Search) that you can add to your home screen: continue watching, mark episodes, suggestions, thumbs per viewer and your lists.
- Several subscriptions and several profiles. Each profile is its own playlist in your TV app.
- A subscription that your provider reports as expired is switched off automatically, with a notification, and switches back on by itself once you renew.
- Respects your provider's connection limit: Couchlist never keeps a stream open (playback is a redirect to your provider) and only fetches the list when a connection is free.
- Optional TMDB enrichment (year, poster, rating, genres, age rating, episode dates). Every title is looked up by exact name; genres and age ratings are filled in gradually in the background, so the genre filter grows over the first hours. Titles TMDB cannot match exactly have no genre.

## Optional integrations

Couchlist works with just your Xtream subscription. The only Python packages it needs are Flask, requests and waitress, installed by Docker. Everything below is optional and set up in the web page.

| Service | What it adds | What you need | Where |
|---|---|---|---|
| [TMDB](https://www.themoviedb.org/settings/api) | Missing years, posters and ratings, genres and the genre filter, recommendations, upcoming episodes, age limits | Free account and API token or key | Setup, or Manage → Settings |
| [Trakt](https://trakt.tv/oauth/applications) | Sync watch history, use your watchlist and lists as playlists | Free account and your own API app (client id and secret) | Manage → Settings |
| [Telegram](https://core.telegram.org/bots) | Notifications | A bot token and your chat id | Manage → Settings, per profile |
| [ntfy](https://ntfy.sh) | Push notifications | A topic on ntfy.sh or your own server | Manage → Settings, per profile |
| WhatsApp via [Evolution API](https://github.com/EvolutionAPI/evolution-api) | Notifications in WhatsApp | Your own Evolution API server with a linked WhatsApp number (address, instance, API key) | Manage → Settings |
| Webhook | Notifications to n8n or anything else that accepts a POST | A URL | Manage → Settings |
| Home Assistant | Sensors such as new titles today and connections in use | Home Assistant with a REST sensor; the page shows the YAML | Manage → Settings |

Evolution API is a third-party, unofficial WhatsApp gateway. Using it is at your own risk.

## Getting started

You need Docker with Compose 2.24 or newer. A ready-made image (amd64 and arm64) is published on every change at `ghcr.io/rioohhh/couchlist`, so there is nothing to build:

```
mkdir couchlist && cd couchlist
curl -O https://raw.githubusercontent.com/Rioohhh/couchlist/main/compose.yml
docker compose up -d
```

Data is stored in `./data`. Prefer to build it yourself? Clone the repository and run `docker compose up -d --build`.

The image tags are `latest` (newest on `main`), a version such as `1.2.0` for releases, and a short commit id.

## First-run setup

Open `http://<server>:8120`. A fresh installation shows a setup screen:

1. language (Dutch or English);
2. your subscription (server, username, password), with a button to test the connection;
3. a name for the first profile, a password for the TV app and, optionally, an access code for the web page;
4. optionally a TMDB key.

![Setup](docs/screenshots/setup.png)

The last screen shows what to enter in your TV app: *add playlist → Xtream Codes* → server `http://<server>:8120`, with the username and password shown. More subscriptions, profiles and notifications can be added under **Manage → Settings**.

You do not need an `.env` file; `.env.example` shows what you can fix with one.

## Updating

```
docker compose pull
docker compose up -d
```

If you built it yourself: `git pull` and `docker compose up -d --build`.

## Menu PIN

Under **Manage** you can set a PIN. It keeps housemates out of the settings; it is not protection against attackers.
Forgot the PIN? Remove it on the server:

```
docker exec couchlist python -c "import sqlite3;c=sqlite3.connect('/data/tracker.db');c.execute(\"delete from meta where k='beheer_pin'\");c.commit()"
```

## Please note

- The web page has **no login by default** (the access code is optional). Run the setup right after the first start and never expose the tracker to the internet.
- Provider passwords are stored in the database (`data/tracker.db`); protect that folder.
- Use this only with subscriptions you are entitled to use. This project provides no content.
- This product uses the TMDB API but is not endorsed or certified by TMDB.

## Development

```
python -m venv .venv
.venv/bin/pip install -r requirements.txt
DATA_DIR=./data python app.py
```

`tools/mock_xtream.py` is a fake provider for testing. Extensions live in `features/` (see `features/README.md`, in Dutch).

## Licence

MIT
