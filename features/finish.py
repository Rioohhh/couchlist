"""Afkijk-detectie: 'gezien' (en Trakt) pas als je een film/aflevering (bijna) hebt uitgekeken.

De tracker ziet alleen dat het afspelen start (redirect naar de provider). Of je blijft kijken leiden we af uit het aantal
actieve verbindingen bij de provider (een kleine API-aanroep, geen extra lijn): zodra er geen verbinding meer is, vergelijken we
de verstreken tijd met de speelduur. >= 80% -> gezien; minder -> alleen 'bezig'. Zonder bekende speelduur: film 90 min, aflevering 40 min.

Kijken in delen wordt opgeteld (tabel finish_watched): pauzeren en later verderkijken telt mee. De positie in de film kennen we
niet, dus twee keer hetzelfde begin kijken telt ook dubbel; daarom vervalt de teller na 30 dagen en tellen korte stukjes niet.
"""
import json
import threading
import time

LOOP = 150          # seconden tussen controles
DONE = 0.80         # aandeel van de speelduur dat je gekeken moet hebben
MIN_PART = 300      # korter dan dit is zappen en telt niet mee
KEEP = 30 * 86400   # zo lang blijven eerdere delen meetellen
GRACE = 600         # provider laat de verbinding nog even open staan na stoppen
TIMEOUT = 1.6       # na zoveel keer de speelduur zonder stop-signaal beschouwen we het als afgekeken


def register(core):
    core.db().executescript("""create table if not exists finish_pending(profile_id integer, kind text, ext_id text,
        start integer, runtime integer, provider_id integer, primary key(profile_id, kind, ext_id));
        create table if not exists finish_watched(profile_id integer, kind text, ext_id text, secs integer, ts integer,
        primary key(profile_id, kind, ext_id));""")

    def runtime_of(kind, ext_id):
        try:
            if kind == "vod":
                r = core.Q("select details from items where kind='vod' and ext_id=?", ext_id)
                info = (json.loads(r[0]["details"]).get("info") or {}) if r and r[0]["details"] else {}
                secs = core.inum(info.get("duration_secs"))
                if not secs and info.get("duration"):
                    h = [core.inum(x) for x in str(info["duration"]).split(":")]
                    secs = sum(v * m for v, m in zip(reversed(h), (1, 60, 3600)))
                return secs or 90 * 60
            e = core.Q("select series_ext from eps where ep_id=?", ext_id)
            if e:
                r = core.Q("select details from items where kind='series' and ext_id=?", e[0][0])
                d = json.loads(r[0]["details"]) if r and r[0]["details"] else {}
                eps = d.get("episodes") or {}
                raw = str(int(ext_id) % core.PB)
                for lst in (eps.values() if isinstance(eps, dict) else [eps]):
                    for x in (lst if isinstance(lst, list) else [lst]):
                        if str(x.get("id")) == raw:
                            s = core.inum((x.get("info") or {}).get("duration_secs"))
                            if s:
                                return s
        except Exception:  # noqa: BLE001
            pass
        return 90 * 60 if kind == "vod" else 40 * 60

    def provider_of(kind, ext_id):
        if kind == "vod":
            r = core.Q("select provider_id from items where kind='vod' and ext_id=?", ext_id)
        else:
            r = core.Q("select i.provider_id from eps e join items i on i.kind='series' and i.ext_id=e.series_ext "
                       "where e.ep_id=?", ext_id)
        return r[0][0] if r else 1

    def bank(row, secs):
        """Tel een gekeken deel op; geeft het totaal in seconden."""
        key = (row["profile_id"], row["kind"], row["ext_id"])
        r = core.Q("select secs, ts from finish_watched where profile_id=? and kind=? and ext_id=?", *key)
        total = r[0]["secs"] if r and time.time() - r[0]["ts"] < KEEP else 0
        secs = int(min(secs, row["runtime"]))
        if secs >= MIN_PART:
            total += secs
            core.X("insert or replace into finish_watched values(?,?,?,?,?)", *key, total, int(time.time()))
        return total

    def single_line(prov_id):
        try:
            return (core.prov_get(prov_id)["max_lines"] or 1) == 1
        except Exception:  # noqa: BLE001
            return False

    def close_previous(p, kind, ext_id, prov_id):
        """Een nieuwe start beëindigt het vorige deel: van dezelfde titel, en bij één lijn van alles op dat abonnement."""
        now = int(time.time())
        one = single_line(prov_id)
        for r in core.Q("select * from finish_pending where provider_id=?", prov_id):
            same = (r["profile_id"], r["kind"], r["ext_id"]) == (p["id"], kind, ext_id)
            if same or one:
                finish(r, bank(r, now - r["start"]) >= DONE * r["runtime"])

    def on_played(p, kind, ext_id):
        if kind not in ("vod", "ep"):
            return
        prov_id = provider_of(kind, ext_id)
        close_previous(p, kind, ext_id, prov_id)
        core.X("insert or replace into finish_pending values(?,?,?,?,?,?)", p["id"], kind, ext_id, int(time.time()),
               runtime_of(kind, ext_id), prov_id)

    def finish(row, seen):
        pr = core.Q("select * from profiles where id=?", row["profile_id"])
        core.X("delete from finish_pending where profile_id=? and kind=? and ext_id=?", row["profile_id"], row["kind"], row["ext_id"])
        if not (seen and pr):
            return
        core.X("delete from finish_watched where profile_id=? and kind=? and ext_id=?", row["profile_id"], row["kind"], row["ext_id"])
        cur = core.Q("select status from state where profile_id=? and kind=? and ext_id=?", row["profile_id"], row["kind"], row["ext_id"])
        if cur and cur[0]["status"] == "ignore":
            return
        core.X("insert or replace into state values(?,?,?,?,?)", row["profile_id"], row["kind"], row["ext_id"], "seen", int(time.time()))
        core._hooks("finished", pr[0], row["kind"], row["ext_id"])

    def active(prov_id):
        try:
            pv = core.prov_get(prov_id)
            return core.inum(core.api(pv).get("user_info", {}).get("active_cons"))
        except Exception:  # noqa: BLE001
            return None

    def check():
        rows = core.Q("select * from finish_pending")
        by_prov = {}
        for r in rows:
            by_prov.setdefault(r["provider_id"], []).append(r)
        now = int(time.time())
        for pid, lst in by_prov.items():
            # alleen vragen als er iets kan zijn afgelopen; minimaal 3 minuten na de start
            lst = [r for r in lst if now - r["start"] >= 180]
            if not lst:
                continue
            act = active(pid)
            for r in lst:
                el = now - r["start"]
                if act == 0:  # geen verbinding meer: gestopt (verbinding sluit soms enkele minuten later)
                    finish(r, bank(r, el - 120) >= DONE * r["runtime"])
                elif el > TIMEOUT * r["runtime"] + GRACE:
                    finish(r, True)

    def worker():
        while True:
            time.sleep(LOOP)
            try:
                check()
            except Exception:  # noqa: BLE001
                pass

    core.finish_check = check

    core.EXT["played"].append(on_played)
    threading.Thread(target=worker, daemon=True).start() if __import__("os").environ.get("NO_SYNC") != "1" else None
