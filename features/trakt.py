"""Trakt-koppeling per profiel: kijkgeschiedenis naar Trakt sturen, gezien/watchlist van Trakt overnemen.
Zie features/README.md. Eigen tabellen beginnen met trakt_. Zonder ingestelde Trakt-app doet de module niets.

  trakt_tok   per profiel: tokens (nooit via de API terug), gebruikersnaam, schakelaars, tellers, importplanning
  trakt_dev   lopende device-code-koppeling
  trakt_q     wachtrij (haken voegen alleen toe; een achtergrondthread verwerkt, met retries)
  trakt_sent  wat al op Trakt staat (geen dubbele uploads; ook wat we importeerden)
  trakt_wl    watchlist-items die al zijn overgenomen
  trakt_log   korte logboek (o.a. 'geen TMDB-id')
"""
import json
import os
import threading
import time
from datetime import datetime, timezone

import requests
from flask import abort, jsonify, request

API = os.environ.get("TRAKT_API", "https://api.trakt.tv").rstrip("/")
UA = "iptv-tracker/1.0 (Trakt-koppeling)"
OOB = "urn:ietf:wg:oauth:2.0:oob"
HOUR = 3600
IMPORT_EVERY = 6 * HOUR
GIVE_UP = 14 * 86400
BATCH = 100


def iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def register(core):  # noqa: C901
    Q, X, app = core.Q, core.X, core.app
    cget, cset = core.cfg_get, core.cfg_set

    con = core.db()
    con.executescript("""
    create table if not exists trakt_tok(profile_id integer primary key, access text, refresh text, expires integer default 0,
      username text default '', send integer default 1, wl integer default 0, sent integer default 0, imported integer default 0,
      wl_n integer default 0, last_sync integer default 0, next_import integer default 0, force integer default 0,
      act text default '{}', fp text default '', err text default '', bad integer default 0, created integer);
    create table if not exists trakt_dev(profile_id integer primary key, device_code text, user_code text, url text,
      expires integer, interval integer default 5, next_poll integer default 0, err text default '');
    create table if not exists trakt_q(id integer primary key, profile_id integer, action text, kind text, ext_id text,
      ts integer, tries integer default 0, next_try integer default 0, status text default 'new', note text default '');
    create index if not exists trakt_q_st on trakt_q(status, next_try);
    create table if not exists trakt_sent(profile_id integer, kind text, ext_id text, ts integer,
      primary key(profile_id, kind, ext_id));
    create table if not exists trakt_wl(profile_id integer, kind text, tmdb_id integer, primary key(profile_id, kind, tmdb_id));
    create table if not exists trakt_log(id integer primary key, profile_id integer, ts integer, text text);
    """)
    con.commit()
    con.close()

    wake = threading.Event()
    rl = threading.Lock()      # één verzoek tegelijk, minstens ~1 s ertussen
    tlock = threading.Lock()   # tokens verversen
    last = [0.0]
    hold = [0.0]

    # ---------- basis ----------
    def creds():
        return cget("trakt_client_id", "").strip(), cget("trakt_client_secret", "").strip()

    def sec_(d, sec):
        if sec:
            d["client_secret"] = sec
        return d

    def configured():
        c, s = creds()
        return bool(c)  # bij een PKCE-app (publieke client) bestaat er geen secret

    def log(pid, text):
        try:
            X("insert into trakt_log(profile_id,ts,text) values(?,?,?)", pid, int(time.time()), str(text)[:300])
            X("delete from trakt_log where id not in (select id from trakt_log order by id desc limit 300)")
        except Exception:  # noqa: BLE001
            pass

    def call(method, path, token=None, body=None):
        """Eén Trakt-verzoek met ~1 req/s en 429-afhandeling. Geeft Response of gooit een uitzondering."""
        cid, _ = creds()
        h = {"Content-Type": "application/json", "trakt-api-version": "2", "trakt-api-key": cid, "User-Agent": UA}
        if token:
            h["Authorization"] = "Bearer " + token
        r = None
        for _ in range(3):
            with rl:
                w = max(last[0] + 1.05, hold[0]) - time.time()
                if w > 0:
                    time.sleep(min(w, 65))
                try:
                    r = requests.request(method, API + path, headers=h, data=json.dumps(body) if body is not None else None,
                                         timeout=25)
                finally:
                    last[0] = time.time()
                if r.status_code == 429:
                    try:
                        ra = int(r.headers.get("Retry-After") or 5)
                    except ValueError:
                        ra = 5
                    hold[0] = time.time() + min(max(ra, 1), 60)
                    continue
            return r
        return r

    def tok_row(pid):
        r = Q("select * from trakt_tok where profile_id=?", pid)
        return r[0] if r else None

    def save_tokens(pid, d):
        created = int(d.get("created_at") or time.time())
        exp = created + int(d.get("expires_in") or 7776000)
        X("update trakt_tok set access=?, refresh=?, expires=?, bad=0, err='' where profile_id=?",
          d["access_token"], d["refresh_token"], exp, pid)

    def refresh(pid, force=False):
        """Ververs het token als het bijna verloopt. Geeft het (nieuwe) access-token of None."""
        with tlock:
            t = tok_row(pid)
            if not t or t["bad"]:
                return None
            if not force and t["expires"] > time.time() + 600:
                return t["access"]
            cid, sec = creds()
            try:
                r = call("POST", "/oauth/token", None, sec_(dict(refresh_token=t["refresh"], client_id=cid,
                                                                 redirect_uri=OOB, grant_type="refresh_token"), sec))
            except requests.RequestException:
                return t["access"] if t["expires"] > time.time() + 30 else None
            if r.status_code == 200:
                try:
                    save_tokens(pid, r.json())
                    return tok_row(pid)["access"]
                except (ValueError, KeyError):
                    return None
            if r.status_code in (400, 401, 403):
                X("update trakt_tok set bad=1, err=? where profile_id=?", "Verbinding verlopen: koppel opnieuw", pid)
                log(pid, "Token kon niet worden verversd: opnieuw koppelen nodig")
                return None
            return t["access"] if t["expires"] > time.time() + 30 else None

    def ucall(pid, method, path, body=None):
        """Verzoek namens een profiel (met token-verversing en één herstelpoging bij 401)."""
        tk = refresh(pid)
        if not tk:
            return None
        r = call(method, path, tk, body)
        if r.status_code == 401:
            tk = refresh(pid, force=True)
            if not tk:
                return None
            r = call(method, path, tk, body)
        return r

    # ---------- wachtrij (haken) ----------
    def enqueue(pid, action, kind, ext):
        t = tok_row(pid)
        if not t or t["bad"] or not t["send"] or not configured():
            return
        ext = str(ext)
        # tegengestelde nog niet verwerkte actie voor hetzelfde item vervalt
        X("delete from trakt_q where profile_id=? and kind=? and ext_id=? and action=? and status in ('new','wait')",
          pid, kind, ext, "remove" if action == "add" else "add")
        known = bool(Q("select 1 from trakt_sent where profile_id=? and kind=? and ext_id=?", pid, kind, ext))
        if action == "add" and known:
            return
        if action == "remove" and not known:
            return
        if Q("select 1 from trakt_q where profile_id=? and kind=? and ext_id=? and action=? and status in ('new','wait')",
             pid, kind, ext, action):
            return
        X("insert into trakt_q(profile_id,action,kind,ext_id,ts) values(?,?,?,?,?)", pid, action, kind, ext, int(time.time()))
        wake.set()

    def hook_finished(p, kind, ext_id):  # alleen afgekeken titels (niet na een paar minuten stoppen)
        if kind in ("vod", "ep"):
            enqueue(p["id"], "add", kind, ext_id)

    def hook_state(p, kind, ext_id, status):
        if kind in ("vod", "ep"):
            if status == "seen":
                enqueue(p["id"], "add", kind, ext_id)
            elif status is None:
                enqueue(p["id"], "remove", kind, ext_id)

    core.EXT.setdefault("finished", []).append(hook_finished)
    core.EXT["state"].append(hook_state)
    core.EXT["jitem"].append(lambda r: {"tmdb_id": r["tmdb_id"]} if r["tmdb_id"] else {})

    # ---------- uploaden ----------
    def find_tmdb(kind, ext):
        """TMDB-id zoeken voor een titel die er nog geen heeft: eerst bij andere versies, anders via TMDB-zoekopdracht."""
        r = Q("select * from items where kind=? and ext_id=? limit 1", kind, ext)
        if not r:
            return None
        r = r[0]
        if r["tmdb_id"]:
            return r["tmdb_id"]
        try:
            sib = Q("select i.tmdb_id from items i join versions_item v on v.item_id=i.id where i.tmdb_id is not null and "
                    "v.group_key=(select group_key from versions_item where item_id=?) limit 1", r["id"])
        except Exception:  # noqa: BLE001
            sib = []
        tid = sib[0][0] if sib else None
        if not tid and core.tmdb_enabled():
            try:
                title = core.tmdb_title(r["name"])
                y = core.year_from_name(r["name"]) or (r["year"] or "")
                path = "/search/movie" if kind == "vod" else "/search/tv"
                extra = ({"year": y} if kind == "vod" else {"first_air_date_year": y}) if y else {}
                res = core.tmdb(path, query=title, include_adult="false", **extra).get("results", [])
                if not res and extra:
                    res = core.tmdb(path, query=title, include_adult="false").get("results", [])
                nt = core.norm(title)
                cands = [x for x in res if nt in (core.norm(x.get("title") or x.get("name") or ""),
                                                  core.norm(x.get("original_title") or x.get("original_name") or ""))]
                if cands:
                    tid = max(cands, key=lambda x: x.get("popularity", 0)).get("id")
            except Exception:  # noqa: BLE001  (limiet of netwerk: later opnieuw)
                return None
        if tid:
            X("update items set tmdb_id=? where kind=? and ext_id=? and tmdb_id is null", tid, kind, ext)
        return tid

    def resolve(kind, ext):
        """-> ((type, tmdb, season, num) | None, reden)"""
        if kind == "vod":
            tid = find_tmdb("vod", ext)
            return ((("movie", tid, None, None), "") if tid else (None, "geen TMDB-id"))
        e = Q("select series_ext, season, num from eps where ep_id=?", ext)
        if not e:
            return None, "aflevering onbekend (serie nog niet geopend)"
        tid = find_tmdb("series", e[0]["series_ext"])
        if not tid:
            return None, "geen TMDB-id"
        return ("ep", tid, e[0]["season"], e[0]["num"]), ""

    def payload(items, with_time):
        movies, shows = [], {}
        for ts, (typ, tmdb, se, nu) in items:
            w = {"watched_at": iso(ts)} if with_time else {}
            if typ == "movie":
                movies.append(dict(ids={"tmdb": tmdb}, **w))
            else:
                seasons = shows.setdefault(tmdb, {})
                seasons.setdefault(se or 0, []).append(dict(number=nu or 0, **w))
        out = {}
        if movies:
            out["movies"] = movies
        if shows:
            out["shows"] = [dict(ids={"tmdb": tm}, seasons=[dict(number=s, episodes=e) for s, e in sorted(ss.items())])
                            for tm, ss in shows.items()]
        return out

    def fail_rows(rows, note, hard=False):
        now = int(time.time())
        for r in rows:
            tries = r["tries"] + 1
            if hard or tries >= 8 or now - r["ts"] > GIVE_UP:
                X("update trakt_q set status='fail', tries=?, note=? where id=?", tries, note[:200], r["id"])
            else:
                X("update trakt_q set tries=?, note=?, next_try=? where id=?", tries, note[:200],
                  now + min(300 * 2 ** (tries - 1), 6 * HOUR), r["id"])

    def process_group(pid, action, rows):
        now = int(time.time())
        t = tok_row(pid)
        if not t or t["bad"]:
            return
        if not t["send"]:
            for r in rows:
                X("update trakt_q set status='skip', note='schakelaar uit' where id=?", r["id"])
            return
        ok_rows = []
        for r in rows:
            res, why = resolve(r["kind"], r["ext_id"])
            if not res:
                if now - r["ts"] > GIVE_UP:
                    X("update trakt_q set status='skip', note=? where id=?", why + " (opgegeven)", r["id"])
                else:
                    if r["note"] != why:
                        log(pid, f"{why}: {r['kind']} {r['ext_id']}, later opnieuw proberen")
                    X("update trakt_q set status='wait', tries=tries+1, note=?, next_try=? where id=?", why, now + HOUR, r["id"])
                continue
            ok_rows.append((r, res))
        for i in range(0, len(ok_rows), BATCH):
            chunk = ok_rows[i:i + BATCH]
            body = payload([(r["ts"], res) for r, res in chunk], action == "add")
            try:
                resp = ucall(pid, "POST", "/sync/history" if action == "add" else "/sync/history/remove", body)
            except requests.RequestException as e:
                fail_rows([r for r, _ in chunk], "netwerkfout: " + type(e).__name__)
                return
            if resp is None:
                fail_rows([r for r, _ in chunk], "geen geldig token")
                return
            if resp.status_code >= 500 or resp.status_code in (408, 429):
                fail_rows([r for r, _ in chunk], f"Trakt-fout {resp.status_code}")
                return
            if resp.status_code >= 300:
                fail_rows([r for r, _ in chunk], f"Trakt weigerde ({resp.status_code})", hard=True)
                continue
            try:
                nf = (resp.json() or {}).get("not_found") or {}
            except ValueError:
                nf = {}
            bad_movies = {(m.get("ids") or {}).get("tmdb") for m in nf.get("movies") or []}
            bad_shows = {(m.get("ids") or {}).get("tmdb") for m in nf.get("shows") or []}
            n_ok = 0
            for r, (typ, tmdb, se, nu) in chunk:
                if tmdb in (bad_movies if typ == "movie" else bad_shows):
                    X("update trakt_q set status='skip', note='niet gevonden op Trakt' where id=?", r["id"])
                    log(pid, f"Niet gevonden op Trakt (TMDB {tmdb}): {r['kind']} {r['ext_id']}")
                    continue
                X("update trakt_q set status='done', note='' where id=?", r["id"])
                if action == "add":
                    X("insert or replace into trakt_sent values(?,?,?,?)", pid, r["kind"], r["ext_id"], now)
                    n_ok += 1
                else:
                    X("delete from trakt_sent where profile_id=? and kind=? and ext_id=?", pid, r["kind"], r["ext_id"])
            if n_ok:
                X("update trakt_tok set sent=sent+?, last_sync=? where profile_id=?", n_ok, int(time.time()), pid)

    def process_queue():
        now = int(time.time())
        rows = Q("select * from trakt_q where status in ('new','wait') and next_try<=? order by id limit 300", now)
        groups = {}
        for r in rows:
            groups.setdefault((r["profile_id"], r["action"]), []).append(r)
        for (pid, action), lst in groups.items():
            # eerst verwijderen of toevoegen: volgorde van wachtrij-id binnen de groep blijft behouden
            try:
                process_group(pid, action, lst)
            except Exception as e:  # noqa: BLE001
                fail_rows(lst, "fout: " + type(e).__name__)
        return bool(rows)

    # ---------- importeren ----------
    def fingerprint():
        a = Q("select count(*) from items where tmdb_id is not null and kind in ('vod','series')")[0][0]
        b = Q("select count(*) from eps")[0][0]
        return f"{a}:{b}"

    def g(d, *path):
        for k in path:
            d = (d or {}).get(k) if isinstance(d, dict) else None
        return d

    def do_import(pid):  # noqa: C901
        t = tok_row(pid)
        now = int(time.time())
        force = bool(t["force"])
        X("update trakt_tok set force=0 where profile_id=?", pid)
        r = ucall(pid, "GET", "/sync/last_activities")
        if r is None:
            X("update trakt_tok set next_import=? where profile_id=?", now + 1800, pid)
            return
        if r.status_code != 200:
            X("update trakt_tok set err=?, next_import=? where profile_id=?", f"Trakt-fout {r.status_code} bij ophalen", now + 1800, pid)
            return
        acts = r.json()
        old = json.loads(t["act"] or "{}")
        fp = fingerprint()
        lib = force or fp != t["fp"]
        new = dict(old)
        cur = dict(mw=g(acts, "movies", "watched_at"), ew=g(acts, "episodes", "watched_at"),
                   mwl=g(acts, "movies", "watchlisted_at"), swl=g(acts, "shows", "watchlisted_at"))

        st = {(x["kind"], x["ext_id"]): x["status"] for x in Q("select kind, ext_id, status from state where profile_id=?", pid)}
        writes, sent_rows = [], []
        imported = 0

        def put(kind, ext, status, only_if=None):
            """Zet status; nooit 'ignore' overschrijven. Geeft True als er iets veranderde."""
            c = st.get((kind, ext))
            if c == "ignore" or c == status:
                return False
            if only_if is not None and c not in only_if:
                return False
            st[(kind, ext)] = status
            writes.append((pid, kind, ext, status, now))
            return True

        if lib or cur["mw"] != old.get("mw"):
            r = ucall(pid, "GET", "/sync/watched/movies")
            if r is not None and r.status_code == 200:
                ids = {(m.get("movie") or {}).get("ids", {}).get("tmdb") for m in r.json()}
                for it in Q("select ext_id, tmdb_id from items where kind='vod' and tmdb_id is not null"):
                    if it["tmdb_id"] in ids:
                        sent_rows.append((pid, "vod", it["ext_id"], now))
                        if put("vod", it["ext_id"], "seen"):
                            imported += 1
                new["mw"] = cur["mw"]
            else:
                raise RuntimeError("films ophalen mislukt")
        if lib or cur["ew"] != old.get("ew"):
            r = ucall(pid, "GET", "/sync/watched/shows")
            if r is not None and r.status_code == 200:
                shows = {}
                for s in r.json():
                    tm = (s.get("show") or {}).get("ids", {}).get("tmdb")
                    if tm:
                        shows[tm] = {(se.get("number"), e.get("number")) for se in s.get("seasons") or []
                                     for e in se.get("episodes") or []}
                for it in Q("select ext_id, tmdb_id from items where kind='series' and tmdb_id is not null"):
                    if it["tmdb_id"] not in shows:
                        continue
                    watched = shows[it["tmdb_id"]]
                    eps = Q("select ep_id, season, num from eps where series_ext=?", it["ext_id"])
                    n = 0
                    for e in eps:
                        if (e["season"], e["num"]) in watched:
                            n += 1
                            sent_rows.append((pid, "ep", e["ep_id"], now))
                            if put("ep", e["ep_id"], "seen"):
                                imported += 1
                    if eps and n == len(eps):
                        put("series", it["ext_id"], "seen")
                    else:
                        put("series", it["ext_id"], "bezig", only_if=(None, "want", "bezig"))
                new["ew"] = cur["ew"]
            else:
                raise RuntimeError("series ophalen mislukt")
        wl_added = 0
        if t["wl"] and (lib or cur["mwl"] != old.get("mwl") or cur["swl"] != old.get("swl")):
            for kind, typ, path in (("vod", "movie", "movies"), ("series", "show", "shows")):
                r = ucall(pid, "GET", f"/sync/watchlist/{path}")
                if r is None or r.status_code != 200:
                    raise RuntimeError("watchlist ophalen mislukt")
                done = {x[0] for x in Q("select tmdb_id from trakt_wl where profile_id=? and kind=?", pid, kind)}
                lib_items = {}
                for it in Q("select ext_id, tmdb_id from items where kind=? and tmdb_id is not null", kind):
                    lib_items.setdefault(it["tmdb_id"], []).append(it["ext_id"])
                for e in r.json():
                    m = e.get(typ) or {}
                    tm = (m.get("ids") or {}).get("tmdb")
                    if not tm or tm in done:
                        continue
                    if tm in lib_items:
                        for ext in lib_items[tm]:
                            put(kind, ext, "want", only_if=(None,))
                    elif m.get("title"):
                        yr = str(m.get("year") or "")
                        if not Q("select 1 from watch where profile_id=? and lower(q)=lower(?) and kind=?", pid, m["title"], kind):
                            wid = X("insert into watch(profile_id,q,kind,year,created) values(?,?,?,?,?)",
                                    pid, m["title"], kind, yr, now).lastrowid
                            try:
                                w = Q("select * from watch where id=?", wid)[0]
                                c2 = core.db()
                                c2.executemany("insert or ignore into watch_hits values(?,?,?)",
                                               [(wid, x["id"], now) for x in core.watch_matches(w)])
                                c2.commit()
                                c2.close()
                            except Exception:  # noqa: BLE001
                                pass
                    X("insert or ignore into trakt_wl values(?,?,?)", pid, kind, tm)
                    wl_added += 1
            new["mwl"], new["swl"] = cur["mwl"], cur["swl"]
        c = core.db()
        c.executemany("insert or replace into state values(?,?,?,?,?)", writes)
        c.executemany("insert or ignore into trakt_sent values(?,?,?,?)", sent_rows)
        c.execute("update trakt_tok set act=?, fp=?, imported=imported+?, wl_n=wl_n+?, last_sync=?, next_import=?, err='' "
                  "where profile_id=?", (json.dumps(new), fp, imported, wl_added, now, now + IMPORT_EVERY, pid))
        c.commit()
        c.close()
        try:
            sync_lists(pid)
        except Exception as e:  # noqa: BLE001
            log(pid, f"Trakt-lijsten bijwerken mislukt: {e}")
        if imported or wl_added:
            log(pid, f"Van Trakt overgenomen: {imported} gezien, {wl_added} watchlist")

    # ---------- Trakt-lijsten als tv-playlists ----------
    def lib_index(kind):
        idx_t, idx_n = {}, {}
        for it in Q("select ext_id, tmdb_id, name, year from items where kind=? and removed_at is null", kind):
            if it["tmdb_id"]:
                idx_t.setdefault(it["tmdb_id"], []).append(it["ext_id"])
            idx_n.setdefault(core.norm(core.tmdb_title(it["name"])), []).append((it["ext_id"], it["year"] or ""))
        return idx_t, idx_n

    def match_lib(idx, m):
        idx_t, idx_n = idx
        tm = (m.get("ids") or {}).get("tmdb")
        if tm and tm in idx_t:
            return idx_t[tm]
        y = m.get("year")
        out = []
        for ext, yr in idx_n.get(core.norm(m.get("title") or ""), []):
            if not y or not yr or not yr.isdigit() or abs(int(yr) - int(y)) <= 1:
                out.append(ext)
        return out

    def trakt_entries(pid, src_id):
        """-> lijst (soort, trakt-object) of None bij een fout."""
        out = []
        if src_id == "watchlist":
            paths = [("vod", "movie", "/sync/watchlist/movies"), ("series", "show", "/sync/watchlist/shows")]
        else:
            paths = [(None, None, f"/users/me/lists/{src_id}/items/movie,show")]
        for kind, typ, path in paths:
            r = ucall(pid, "GET", path)
            if r is None or r.status_code != 200:
                return None
            for e in r.json():
                t = typ or e.get("type")
                if t in ("movie", "show") and e.get(t):
                    out.append(("vod" if t == "movie" else "series", e[t]))
        return out

    def sync_lists(pid):
        lists = Q("select * from pl_list where profile_id=? and src='trakt'", pid)
        if not lists:
            return
        idx = {}
        for l in lists:
            ents = trakt_entries(pid, l["src_id"])
            if ents is None:
                X("update pl_list set src_note=? where id=?", "Trakt-lijst ophalen mislukt, later opnieuw", l["id"])
                continue
            members, missing = set(), []
            for kind, m in ents:
                if kind not in idx:
                    idx[kind] = lib_index(kind)
                exts = match_lib(idx[kind], m)
                if exts:
                    members.update((kind, e) for e in exts)
                else:
                    missing.append(f"{m.get('title')} ({m.get('year') or '?'})")
            c = core.db()
            c.execute("delete from pl_item where list_id=?", (l["id"],))
            c.executemany("insert or ignore into pl_item values(?,?,?)", [(l["id"], k, e) for k, e in members])
            note = f"{len(ents) - len(missing)} van {len(ents)} titels gevonden bij je provider"
            if missing:
                note += "; niet gevonden: " + ", ".join(missing[:8]) + ("…" if len(missing) > 8 else "")
            c.execute("update pl_list set src_note=?, src_ts=? where id=?", (note, int(time.time()), l["id"]))
            c.commit()
            c.close()

    @app.get("/api/trakt/lists")
    def trakt_lists():
        p = core.cur_profile()
        if not tok_row(p["id"]):
            return jsonify(ok=False, error="Dit profiel is niet met Trakt verbonden."), 400
        r = ucall(p["id"], "GET", "/users/me/lists")
        if r is None or r.status_code != 200:
            return jsonify(ok=False, error="Trakt-lijsten ophalen mislukt."), 502
        res = [dict(id="watchlist", name="Watchlist", count=None)]
        for l in r.json():
            res.append(dict(id=str((l.get("ids") or {}).get("trakt")), name=l.get("name"), count=l.get("item_count")))
        return jsonify(ok=True, lists=res)

    @app.post("/api/trakt/link")
    def trakt_link():
        p = core.cur_profile()
        d = request.get_json(force=True)
        sid, name = str(d.get("list_id") or ""), (d.get("name") or "").strip()[:40]
        if not sid or not name or not tok_row(p["id"]):
            abort(400)
        if Q("select 1 from pl_list where profile_id=? and src='trakt' and src_id=?", p["id"], sid):
            return jsonify(ok=False, error="Deze Trakt-lijst is al gekoppeld."), 400
        if Q("select 1 from pl_list where profile_id=? and lower(name)=lower(?)", p["id"], name):
            return jsonify(ok=False, error="Die playlistnaam bestaat al."), 400
        if Q("select count(*) from pl_list where profile_id=?", p["id"])[0][0] >= 10:
            return jsonify(ok=False, error="Maximaal 10 playlists per profiel."), 400
        X("insert into pl_list(profile_id,name,created,src,src_id) values(?,?,?,'trakt',?)", p["id"], name, int(time.time()), sid)
        threading.Thread(target=lambda: sync_lists(p["id"]), daemon=True).start()
        return jsonify(ok=True)

    @app.post("/api/trakt/lists/refresh")
    def trakt_lists_refresh():
        p = core.cur_profile()
        threading.Thread(target=lambda: sync_lists(p["id"]), daemon=True).start()
        return jsonify(ok=True)

    def import_due():
        now = int(time.time())
        for t in Q("select profile_id from trakt_tok where bad=0 and (force=1 or next_import<=?) order by next_import limit 1", now):
            pid = t["profile_id"]
            try:
                do_import(pid)
            except Exception as e:  # noqa: BLE001
                X("update trakt_tok set err=?, next_import=? where profile_id=?", f"Importeren mislukt: {e}"[:200], now + 1800, pid)
                log(pid, f"Importeren mislukt: {e}")
            return True
        return False

    # ---------- device-code-koppeling ----------
    def poll_device(pid):
        d = Q("select * from trakt_dev where profile_id=?", pid)
        if not d:
            return
        d = d[0]
        now = int(time.time())
        if d["expires"] < now:
            X("update trakt_dev set err='Code verlopen: vraag een nieuwe aan' where profile_id=?", pid)
            return
        cid, sec = creds()
        X("update trakt_dev set next_poll=? where profile_id=?", now + d["interval"], pid)
        r = call("POST", "/oauth/device/token", None, sec_(dict(code=d["device_code"], client_id=cid), sec))
        if r.status_code == 200:
            j = r.json()
            X("insert or replace into trakt_tok(profile_id, send, wl, created, force, next_import) values(?,?,?,?,1,0)",
              pid, 1, 0, now)
            save_tokens(pid, j)
            X("delete from trakt_dev where profile_id=?", pid)
            try:
                s = ucall(pid, "GET", "/users/settings")
                if s is not None and s.status_code == 200:
                    X("update trakt_tok set username=? where profile_id=?",
                      str((s.json().get("user") or {}).get("username") or ""), pid)
            except (requests.RequestException, ValueError):
                pass
            log(pid, "Gekoppeld aan Trakt")
            wake.set()
        elif r.status_code == 429:
            X("update trakt_dev set interval=interval+5 where profile_id=?", pid)
        elif r.status_code in (404, 409, 410, 418):
            msg = {404: "Ongeldige code", 409: "Code was al gebruikt", 410: "Code verlopen", 418: "Koppeling geweigerd"}[r.status_code]
            X("update trakt_dev set err=? where profile_id=?", msg + ": vraag een nieuwe aan", pid)

    def poll_due():
        now = int(time.time())
        did = False
        for d in Q("select profile_id from trakt_dev where err='' and next_poll<=?", now):
            try:
                poll_device(d["profile_id"])
            except Exception:  # noqa: BLE001
                pass
            did = True
        return did

    def trakt_on():
        v = cget("trakt_on")
        return v == "1" if v in ("0", "1") else configured()

    @app.post("/api/trakt/switch")
    def trakt_switch():
        cset("trakt_on", "1" if (request.get_json(force=True) or {}).get("on") else "0")
        wake.set()
        return jsonify(ok=True)

    # ---------- achtergrondthread ----------
    def loop():
        while True:
            try:
                if configured() and trakt_on():
                    poll_due()
                    busy = process_queue()
                    busy = import_due() or busy
                    if busy:
                        continue
            except Exception as e:  # noqa: BLE001
                print(f"[trakt] lus: {type(e).__name__}: {e}", flush=True)
            wake.wait(3)
            wake.clear()

    if os.environ.get("NO_SYNC") != "1":
        threading.Thread(target=loop, daemon=True, name="trakt").start()

    # ---------- web-API ----------
    def profile(pid):
        r = Q("select * from profiles where id=?", pid)
        return r[0] if r else None

    def need_profile():
        d = request.get_json(force=True, silent=True) or {}
        try:
            p = profile(int(d.get("profile_id") or 0))
        except (TypeError, ValueError):
            p = None
        if not p:
            abort(400)
        return p, d

    @app.get("/api/trakt/config")
    def trakt_config():
        out = []
        for p in Q("select * from profiles order by id"):
            t = tok_row(p["id"])
            qc = {r[0]: r[1] for r in Q("select status, count(*) from trakt_q where profile_id=? group by status", p["id"])}
            dv = Q("select * from trakt_dev where profile_id=?", p["id"])
            d = dict(id=p["id"], name=p["name"], linked=bool(t), username=t["username"] if t else "",
                     send=bool(t["send"]) if t else True, wl=bool(t["wl"]) if t else False,
                     last_sync=t["last_sync"] if t else 0, sent=t["sent"] if t else 0, imported=t["imported"] if t else 0,
                     wl_n=t["wl_n"] if t else 0, err=t["err"] if t else "", bad=bool(t["bad"]) if t else False,
                     queue=dict(pending=qc.get("new", 0), wait=qc.get("wait", 0), fail=qc.get("fail", 0), skip=qc.get("skip", 0)),
                     syncing=bool(t["force"]) if t else False)
            if dv:
                d["device"] = dict(user_code=dv[0]["user_code"], url=dv[0]["url"], expires=dv[0]["expires"], err=dv[0]["err"])
            out.append(d)
        names = {p["id"]: p["name"] for p in Q("select id, name from profiles")}
        logs = [dict(ts=r["ts"], profile=names.get(r["profile_id"], ""), text=r["text"])
                for r in Q("select * from trakt_log order by id desc limit 30")]
        return jsonify(app_set=configured(), on=trakt_on(), profiles=out, log=logs)

    @app.post("/api/trakt/app")
    def trakt_app():
        d = request.get_json(force=True, silent=True) or {}
        if d.get("clear"):
            cset("trakt_client_id", "")
            cset("trakt_client_secret", "")
            return jsonify(ok=True)
        cid, sec = str(d.get("client_id") or "").strip(), str(d.get("client_secret") or "").strip()
        if cid:
            cset("trakt_client_id", cid)
        if sec:
            cset("trakt_client_secret", sec)
        wake.set()
        return jsonify(ok=True, app_set=configured())

    @app.post("/api/trakt/connect")
    def trakt_connect():
        p, _ = need_profile()
        if not configured():
            return jsonify(ok=False, error="Vul eerst de Trakt-app (client-id; secret alleen als je app er een heeft) in"), 400
        cid, _s = creds()
        try:
            r = call("POST", "/oauth/device/code", None, dict(client_id=cid))
            j = r.json() if r.status_code == 200 else {}
        except (requests.RequestException, ValueError):
            return jsonify(ok=False, error="Trakt is niet bereikbaar"), 502
        if not j.get("device_code"):
            return jsonify(ok=False, error=f"Trakt weigerde de aanvraag ({r.status_code}): controleer client-id"), 502
        now = int(time.time())
        X("insert or replace into trakt_dev values(?,?,?,?,?,?,?,'')", p["id"], j["device_code"], j["user_code"],
          j.get("verification_url") or "https://trakt.tv/activate", now + int(j.get("expires_in") or 600),
          int(j.get("interval") or 5), now + int(j.get("interval") or 5))
        wake.set()
        return jsonify(ok=True, user_code=j["user_code"], url=j.get("verification_url") or "https://trakt.tv/activate")

    @app.post("/api/trakt/check")
    def trakt_check():
        p, _ = need_profile()
        try:
            poll_device(p["id"])
        except (requests.RequestException, ValueError, KeyError) as e:
            return jsonify(ok=False, error=type(e).__name__)
        t = tok_row(p["id"])
        dv = Q("select err from trakt_dev where profile_id=?", p["id"])
        return jsonify(ok=True, linked=bool(t), username=t["username"] if t else "", err=dv[0]["err"] if dv else "")

    @app.post("/api/trakt/disconnect")
    def trakt_disconnect():
        p, _ = need_profile()
        t = tok_row(p["id"])
        if t and configured():
            try:
                cid, sec = creds()
                call("POST", "/oauth/revoke", None, sec_(dict(token=t["access"], client_id=cid), sec))
            except Exception:  # noqa: BLE001
                pass
        for tb in ("trakt_tok", "trakt_dev", "trakt_q", "trakt_sent", "trakt_wl"):
            X(f"delete from {tb} where profile_id=?", p["id"])
        log(p["id"], "Ontkoppeld van Trakt")
        return jsonify(ok=True)

    @app.post("/api/trakt/profile")
    def trakt_profile():
        p, d = need_profile()
        if not tok_row(p["id"]):
            abort(400)
        if "send" in d:
            X("update trakt_tok set send=? where profile_id=?", 1 if d["send"] else 0, p["id"])
        if "wl" in d:
            X("update trakt_tok set wl=?, act='{}', fp='', force=? where profile_id=?",
              1 if d["wl"] else 0, 1 if d["wl"] else 0, p["id"])
            wake.set()
        return jsonify(ok=True)

    @app.post("/api/trakt/sync")
    def trakt_sync():
        p, _ = need_profile()
        if not tok_row(p["id"]):
            abort(400)
        X("update trakt_tok set force=1 where profile_id=?", p["id"])
        X("update trakt_q set next_try=0, tries=0, status='new' where profile_id=? and status in ('wait','fail')", p["id"])
        wake.set()
        return jsonify(ok=True)
