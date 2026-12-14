# Uitbreidingen (features/*.py)

Elke module heeft `register(core)`; `core` is de module `app` (gebruik `core.Q`, `core.X`, `core.db`, `core.app`, `core.cfg_get/cfg_set`,
`core.fetch_items`, `core.cur_profile`, `core.send_alert`, `core.provs`, `core.api(prov, action, ...)`, `core.tmdb`, enz.).
Een module maakt zijn eigen tabellen (`create table if not exists`, prefix met de modulenaam), voegt routes toe met `@core.app.get/post("/api/<naam>/...")`
en kan haken registreren:

- `core.EXT["virt"].append((n, "★ Naam", ("vod","series"), fn(pid, kind) -> rijen))` — extra virtuele TiviMate-categorie (n = 6..9, vrij kiezen, uniek)
- `core.EXT["item_filters"].append(fn(pid, kind) -> (sql_fragment, args) | None)` — extra WHERE op alias `i` (items) per profiel
- `core.EXT["after_sync"].append(fn())` — na elke ophaalronde (en dagelijkse taken: zelf datum bijhouden in meta)
- `core.EXT["jitem"].append(fn(row) -> dict)` — extra velden in /api/items en /api/item/<id>
- `core.EXT["senders"].append(fn(profiel_rij, text) -> True/False/None)` — extra meldingskanaal (None = niet van mij)

UI: `static/ext/<naam>.js` wordt automatisch geladen en gebruikt `EXT.views.push({id,label,render(el)})` (extra tabblad),
`EXT.settings.push(async()=>html)` + `EXT.bind.push(()=>{})` (sectie in Instellingen), `EXT.detail.push(item=>html)` (in detailvenster).
Helpers in de pagina: `$`, `esc`, `api`, `post`, `S`, `fmtDate`, `fmtTime`, `tile`, `openItem(id)`.

Regels: nooit de provider-verbinding vasthouden of onnodig gebruiken (één lijn); geen geheimen of persoonlijke gegevens in code of standaardwaarden;
fouten in een module mogen de app niet laten falen (vang uitzonderingen).
- `core.EXT["xtream"].append(fn(profile, action, args) -> JSON | None)` — eigen antwoord op een `player_api.php?action=...` (bv. live-tv); None = niet van mij
- `core.EXT["played"].append(fn(profile, kind, ext_id))` — bij starten van afspelen (kind 'vod' of 'ep'; ext_id is het id met abonnement-ruimte); `core.EXT["state"].append(fn(profile, kind, ext_id, status|None))` — bij handmatig wijzigen van gezien/gewild

Menu: zet de id van een nieuw tabblad in `NAV` (en een pictogram in `ICONS`) in `static/index.html`; anders komt het onder "Overig".
