"""Couchlist: houdt een Xtream-provider bij, filtert per profiel en biedt een eigen Xtream-uitvoer voor de tv-app."""
import gzip
import logging
import json
import os
import hmac
import re
import secrets
import sqlite3
import sys
import threading
import time
import unicodedata
from pathlib import Path

from urllib.parse import quote

import requests
from flask import Flask, Response, abort, g, jsonify, redirect, request, send_file
from werkzeug.security import check_password_hash, generate_password_hash

DATA = Path(os.environ.get("DATA_DIR", "data"))
(DATA / "img").mkdir(parents=True, exist_ok=True)
BASE = os.environ.get("XTREAM_URL", "").rstrip("/")
PUSER = os.environ.get("XTREAM_USER", "")
PPASS = os.environ.get("XTREAM_PASS", "")
OUT_PASS = os.environ.get("OUT_PASS", "")  # leeg: in init_db uit de database, of een nieuw willekeurig wachtwoord
TMDB_KEY = os.environ.get("TMDB_KEY", "")
TMDB_TOKEN = os.environ.get("TMDB_TOKEN", "")
INTERVAL = float(os.environ.get("INTERVAL_HOURS", "6")) * 3600
KINDS = [k for k in os.environ.get("KINDS", "vod,series").split(",") if k in ("vod", "series")]
VOFF = 50_000_000  # stream-id-offset voor virtuele kopieën; (n+1)*VOFF <= PB (n t/m 19: eigen playlists), ruw id < VOFF
PB = 1_000_000_000  # id-ruimte per abonnement: base = index * PB (eerste abonnement 0, dus ongewijzigde id's)
VCAT = 900000       # categorie-id-offset voor virtuele categorieën
DAY = 86400

KCFG = {
    "vod": dict(list="get_vod_streams", cats="get_vod_categories", id="stream_id", img="stream_icon"),
    "series": dict(list="get_series", cats="get_series_categories", id="series_id", img="cover"),
}
# n -> (naam). Categorie-id = VCAT+n, stream-id = echt id + n*VOFF
VIRT = {
    "vod": [(1, "★ Nieuw (7 dagen)"), (2, "★ Mijn lijst"), (3, "★ Aanbevolen")],
    "series": [(1, "★ Nieuw (7 dagen)"), (4, "★ Nieuwe afleveringen"), (5, "★ Verder kijken"),
               (2, "★ Mijn lijst"), (3, "★ Aanbevolen")],
}

# Uitbreidingen in features/*.py (zie features/README.md): elke module heeft register(core).
EXT = dict(virt=[], virt_dyn=[], item_filters=[], after_sync=[], jitem=[], senders=[], daily=[], xtream=[], played=[], state=[], finished=[])

from lang import L, LANGS
import lang

app = Flask(__name__, static_folder="static", static_url_path="/static")
app.json.ensure_ascii = False

SCHEMA = """
create table if not exists items(
 id integer primary key, kind text not null, ext_id text not null, name text, norm text,
 cat_id text, cat_name text, provider_added integer default 0, first_seen integer,
 new_date integer default 0, upd_date integer default 0, updated text, baseline integer default 0,
 seen_run integer, removed_at integer, rating real, year text, poster text, ext text,
 details text, details_at integer default 0, unique(kind, ext_id));
create index if not exists i_kind on items(kind, removed_at);
create table if not exists cats(kind text, cat_id text, name text, primary key(kind, cat_id));
create table if not exists profiles(id integer primary key, slug text unique, name text,
 hide_seen integer default 0, clean integer default 0);
create table if not exists state(profile_id integer, kind text, ext_id text, status text, ts integer,
 primary key(profile_id, kind, ext_id));
create table if not exists hidden(profile_id integer, kind text, cat_id text, primary key(profile_id, kind, cat_id));
create table if not exists plays(id integer primary key, profile_id integer, kind text, ext_id text, ts integer);
create table if not exists state_extra(profile_id integer, kind text, ext_id text, status text,
 primary key(profile_id, kind, ext_id, status));
create table if not exists eps(ep_id text primary key, series_ext text, season integer, num integer, title text);
create table if not exists runs(id integer primary key, started integer, finished integer, kind text,
 ok integer, error text, total integer, added integer, removed integer, updated integer);
create table if not exists meta(k text primary key, v text);
create table if not exists watch(id integer primary key, profile_id integer, q text, kind text default 'all',
 year text default '', created integer, active integer default 1);
create table if not exists providers(id integer primary key, name text, url text, user text, pass text,
 max_lines integer default 1, enabled integer default 1, base integer default 0, created integer);
create table if not exists watch_hits(watch_id integer, item_id integer, ts integer, primary key(watch_id, item_id));
"""


def db():
    con = sqlite3.connect(DATA / "tracker.db", timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("pragma journal_mode=wal")
    return con


def Q(sql, *a):
    con = db()
    try:
        return con.execute(sql, a).fetchall()
    finally:
        con.close()


def X(sql, *a):
    con = db()
    try:
        cur = con.execute(sql, a)
        con.commit()
        return cur
    finally:
        con.close()


def lang_of(cat_name):
    m = re.split(r"[┃|│｜]", cat_name or "", maxsplit=1)
    return m[0].strip().upper()[:12] if len(m) > 1 and m[0].strip() else "OVERIG"


def fix_langs(con, kind=None):
    q = "select distinct cat_name from items" + (" where kind=?" if kind else "")
    for (cn,) in con.execute(q, (kind,) if kind else ()).fetchall():
        lg = lang_of(cn)
        con.execute("update items set lang=? where cat_name=? and coalesce(lang,'')<>?" + (" and kind=?" if kind else ""),
                    (lg, cn, lg) + ((kind,) if kind else ()))
    con.commit()


def init_db():
    con = db()
    con.executescript(SCHEMA)
    for col in ("tmdb_id integer", "tmdb_try integer default 0", "lang text"):
        try:
            con.execute(f"alter table items add column {col}")
        except sqlite3.OperationalError:
            pass
    con.execute("create index if not exists i_catname on items(kind, cat_name)")
    try:
        con.execute("alter table profiles add column lang_order text")
    except sqlite3.OperationalError:
        pass
    con.execute("""update profiles set lang_order='["NL"]' where lang_order is null""")
    try:
        con.execute("alter table profiles add column phone text")
    except sqlite3.OperationalError:
        pass
    for tbl, col in (("items", "provider_id integer default 1"), ("runs", "provider_id integer"),
                     ("profiles", "digest integer default 0"), ("profiles", "token text")):
        try:
            con.execute(f"alter table {tbl} add column {col}")
        except sqlite3.OperationalError:
            pass
    if not con.execute("select 1 from providers").fetchone() and BASE and PUSER:
        con.execute("insert into providers(id,name,url,user,pass,max_lines,enabled,base,created) values(1,'Abonnement 1',?,?,?,1,1,0,?)",
                    (BASE, PUSER, PPASS, int(time.time())))
    con.execute("update items set provider_id=1 where provider_id is null")
    for (pid_,) in con.execute("select id from profiles where token is null or token=''").fetchall():
        con.execute("update profiles set token=? where id=?", (secrets.token_urlsafe(24), pid_))
    fix_langs(con)
    rows = con.execute("select id, name from items where year=''").fetchall()
    con.executemany("update items set year=? where id=?", [(y, i) for i, n in rows if (y := year_from_name(n))])
    if not con.execute("select 1 from meta where k='tmdb_v2'").fetchone():
        con.execute("update items set tmdb_try=0 where tmdb_id is null")
        con.execute("insert into meta values('tmdb_v2','1')")
    con.commit()
    if not con.execute("select 1 from profiles").fetchone():
        con.execute("insert into profiles(slug,name) values('ik','Ik')")
    for (pid_,) in con.execute("select id from profiles where token is null or token=''").fetchall():
        con.execute("update profiles set token=? where id=?", (secrets.token_urlsafe(24), pid_))
    init_setup(con)
    con.commit()
    con.close()


def init_setup(con):
    """Verse installatie: het setupscherm tonen en een eigen tv-wachtwoord maken. Bestaande installaties houden 'tv'."""
    global OUT_PASS
    used = con.execute("select 1 from providers union all select 1 from state limit 1").fetchone()
    if used:
        con.execute("insert or ignore into meta values('setup_done','1')")
    if not OUT_PASS:
        row = con.execute("select v from meta where k='out_pass'").fetchone()
        OUT_PASS = row[0] if row else "tv" if used else new_tv_pass()
        con.execute("insert or ignore into meta values('out_pass',?)", (OUT_PASS,))


def new_tv_pass():
    # Zonder tekens die op elkaar lijken: je typt dit met een afstandsbediening over.
    return "".join(secrets.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(8))


# ---------- hulpfuncties ----------
def norm(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


CLEAN = re.compile(r"^\s*(?:(?:[A-Za-z0-9+ ]{2,10}\s*[│┃｜]\s*)|(?:[A-Z]{2,8}\s*\|\s*)|(?:[│┃｜|][A-Za-z]{2,8}[│┃｜|]\s*)|(?:\[[^\]]{1,12}\]\s*))+")


def clean(n):
    m = CLEAN.sub("", n or "").strip()
    return m or (n or "")


YEAR_MAX = time.localtime().tm_year + 1
TAGS = re.compile(r"\s[-–]\s*(?:4K|UHD|HDR10\+?|HDR|SDR|DV|1080p|720p|FHD|HEVC)(?![A-Za-z0-9])", re.I)


def year_from_name(name):
    n = clean(name)
    m = re.search(r"\((\d{4})\)", n) or re.search(r"(?:\s[-–]\s|\s)((?:19|20)\d{2})\s*$", n)
    if m and 1900 <= int(m.group(1)) <= YEAR_MAX:
        return m.group(1)
    return ""


def fnum(v):
    try:
        f = float(v)
        return f if 0 <= f <= 10 else None
    except (TypeError, ValueError):
        return None


def inum(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return 0


def slugify(s):
    return re.sub(r"[^a-z0-9]+", "", norm(s)) or "profiel"


def safe_err(e, prov=None):
    m = f"{type(e).__name__}: {e}"
    if prov:
        for x in (prov["pass"], prov["user"]):
            if x:
                m = m.replace(x, "***")
    return m[:300]


def provs(enabled=True):
    return Q("select * from providers" + (" where enabled=1" if enabled else "") + " order by id")


def prov_get(pid):
    r = Q("select * from providers where id=?", pid)
    return r[0] if r else None


def prov_by_base(base):
    r = Q("select * from providers where base=?", base)
    return r[0] if r else None


def prov_name(pid):
    return {r["id"]: r["name"] for r in Q("select id,name from providers")}.get(pid, "")


def api(prov, action=None, **p):
    params = {"username": prov["user"], "password": prov["pass"]}
    if action:
        params["action"] = action
    params.update(p)
    # Eén verbinding per keer, daarna dicht: geen keep-alive en geen sessie die open blijft staan.
    r = requests.get(f"{prov['url'].rstrip('/')}/player_api.php", params=params, timeout=(10, 180),
                     headers={"User-Agent": "Mozilla/5.0", "Connection": "close"})
    r.raise_for_status()
    return r.json()


def nsid(base, raw):
    """Id binnen de id-ruimte van het abonnement (cijfers blijven cijfers; eerste abonnement ongewijzigd)."""
    raw = str(raw)
    return str(base + int(raw)) if base and raw.isdigit() else raw


def split_sid(sid):
    """Xtream-id uit de tv-app -> (namespaced ext_id, ruw id)."""
    sid = int(sid)
    pb, rest = divmod(sid, PB)
    raw = rest % VOFF
    # Een tv-app kan nog id's uit de oude telling (stap 1e8, liep over PB heen) in zijn cache hebben:
    # bestaat er geen abonnement op die basis, dan hoort het id bij het eerste abonnement.
    if pb and not prov_by_base(pb * PB):
        pb = 0
    return str(pb * PB + raw), raw


# ---------- synchronisatie ----------
sync_lock = threading.Lock()
wake = threading.Event()


def mk(kind, x, cats, base=0):
    c = KCFG[kind]
    ext = nsid(base, x.get(c["id"]))
    name = (x.get("name") or "").strip()
    cid = str(x.get("category_id") or "")
    cname = cats.get(cid, "?")
    cid = nsid(base, cid) if cid else cid
    yr = str(x.get("year") or x.get("releaseDate") or x.get("release_date") or "")[:4]
    if not yr.isdigit():
        yr = year_from_name(name)
    lm = str(x.get("last_modified") or "")
    return dict(ext=ext, name=name, norm=norm(name), cat_id=cid, cat_name=cname,
                added=inum(x.get("added")), rating=fnum(x.get("rating")), year=yr,
                poster=x.get(c["img"]) or "", container=x.get("container_extension") or "",
                updated=lm, lm=inum(lm) if kind == "series" else 0)


def sync_kind(prov, kind):
    c = KCFG[kind]
    now = int(time.time())
    pid, base = prov["id"], prov["base"]
    con = db()
    rid = con.execute("insert into runs(started,kind,provider_id) values(?,?,?)", (now, kind, pid)).lastrowid
    con.commit()
    try:
        cats = {str(x.get("category_id")): x.get("category_name") or "?" for x in api(prov, c["cats"])}
        lst = api(prov, c["list"])
        if not isinstance(lst, list):
            raise RuntimeError("onverwacht antwoord van provider")
        prev = con.execute("select count(*) from items where kind=? and provider_id=? and removed_at is null", (kind, pid)).fetchone()[0]
        if not lst or (prev >= 100 and len(lst) < prev * 0.5):
            raise RuntimeError(f"verdacht antwoord ({len(lst)} tegen {prev} eerder); niets gewijzigd")
        first = con.execute("select count(*) from items where kind=? and provider_id=?", (kind, pid)).fetchone()[0] == 0
        existing = {r["ext_id"]: r for r in con.execute(
            "select ext_id, updated, upd_date from items where kind=? and provider_id=?", (kind, pid))}
        ins, upd, n_add, n_upd = [], [], 0, 0
        for x in lst:
            if x.get(c["id"]) is None:
                continue
            it = mk(kind, x, cats, base)
            old = existing.get(it["ext"])
            if old is None:
                nd = (it["added"] if first else now)
                ud = it["lm"] if first else 0
                ins.append((kind, it["ext"], it["name"], it["norm"], it["cat_id"], it["cat_name"], it["added"], now,
                            nd, ud, it["updated"], 1 if first else 0, rid, it["rating"], it["year"],
                            it["poster"], it["container"], pid))
                n_add += 1
            else:
                ud = old["upd_date"] or 0
                if kind == "series" and old["updated"] and it["updated"] and old["updated"] != it["updated"]:
                    ud = now
                    n_upd += 1
                upd.append((it["name"], it["norm"], it["cat_id"], it["cat_name"], it["added"], it["rating"],
                            it["year"], it["year"], it["poster"], it["poster"], it["container"], it["updated"], ud, rid, kind, it["ext"]))
        con.executemany("insert into items(kind,ext_id,name,norm,cat_id,cat_name,provider_added,first_seen,new_date,"
                        "upd_date,updated,baseline,seen_run,rating,year,poster,ext,provider_id) values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", ins)
        con.executemany("update items set name=?,norm=?,cat_id=?,cat_name=?,provider_added=?,rating=coalesce(?,rating),year=case when ?<>'' then ? else year end,"
                        "poster=case when ?<>'' then ? else poster end,ext=?,updated=?,upd_date=?,seen_run=?,removed_at=null where kind=? and ext_id=?", upd)
        n_rem = con.execute("update items set removed_at=? where kind=? and provider_id=? and removed_at is null and seen_run<>?",
                            (now, kind, pid, rid)).rowcount
        fix_langs(con, kind)
        con.execute("delete from cats where kind=? and cast(cat_id as integer)>=? and cast(cat_id as integer)<?",
                    (kind, base, base + PB))
        con.executemany("insert or replace into cats values(?,?,?)",
                        [(kind, nsid(base, k), v) for k, v in cats.items()])
        con.execute("update runs set finished=?,ok=1,total=?,added=?,removed=?,updated=? where id=?",
                    (int(time.time()), len(lst), 0 if first else n_add, n_rem, n_upd, rid))
        con.commit()
    except Exception as e:  # noqa: BLE001
        con.execute("update runs set finished=?,ok=0,error=? where id=?", (int(time.time()), safe_err(e, prov), rid))
        con.commit()
    finally:
        con.close()


def sync_provider(prov):
    """True als uitgesteld omdat alle lijnen in gebruik zijn."""
    try:
        acc = api(prov)
        ui = acc.get("user_info", {})
        X("insert or replace into meta values(?,?)", f"account_{prov['id']}", json.dumps(ui))
        limit = prov["max_lines"] or inum(ui.get("max_connections")) or 1
        if inum(ui.get("active_cons")) >= limit:  # er wordt gekeken: de lijn(en) niet storen
            return True
    except Exception as e:  # noqa: BLE001
        X("insert or replace into meta values(?,?)", f"err_{prov['id']}", safe_err(e, prov))
    for k in KINDS:
        sync_kind(prov, k)
    X("insert or replace into meta values(?,?)", f"last_{prov['id']}", str(int(time.time())))
    return False


def run_all(only=None):
    """Geeft True terug als het ophalen (deels) is uitgesteld omdat een provider-lijn in gebruik is."""
    if not sync_lock.acquire(blocking=False):
        return False
    try:
        deferred = False
        for prov in provs():
            if only and prov["id"] != only:
                continue
            if sync_provider(prov):
                deferred = True
        if deferred:
            X("insert or replace into meta values('deferred',?)", str(int(time.time())))
        else:
            X("delete from meta where k='deferred'")
        X("insert or replace into meta values('last_sync',?)", str(int(time.time())))
        for fn in (check_watches, auto_expire, check_expiry, maybe_digest, *EXT["after_sync"]):
            try:
                fn()
            except Exception:  # noqa: BLE001
                pass
        return deferred
    finally:
        sync_lock.release()


only_req = {"id": None}


def loop():
    time.sleep(3)
    while True:
        deferred = run_all(only_req.pop("id", None))
        only_req["id"] = None
        wake.wait(600 if deferred else INTERVAL)  # uitgesteld: over 10 minuten opnieuw proberen
        wake.clear()


# ---------- TMDB-verrijking (jaar, poster, beoordeling ontbreken vaak bij de provider) ----------
def tmdb_cfg():
    m = {r["k"]: r["v"] for r in Q("select k,v from meta where k in ('tmdb_token','tmdb_key')")}
    tok, key = m.get("tmdb_token") or TMDB_TOKEN, m.get("tmdb_key") or TMDB_KEY
    src = "db" if (m.get("tmdb_token") or m.get("tmdb_key")) else ("env" if (TMDB_TOKEN or TMDB_KEY) else "none")
    return tok, key, src


def tmdb_enabled():
    tok, key, _ = tmdb_cfg()
    return bool(tok or key)


def tmdb(path, **p):
    h = {"Accept": "application/json", "Connection": "close"}
    tok, key, _ = tmdb_cfg()
    if tok:
        h["Authorization"] = f"Bearer {tok}"
    else:
        p["api_key"] = key
    r = requests.get(f"https://api.themoviedb.org/3{path}", params=p, headers=h, timeout=15)
    if r.status_code == 429:
        raise RuntimeError("rate limit")
    r.raise_for_status()
    return r.json()


def tmdb_title(name):
    n = re.sub(r"\([^)]*\)|\[[^\]]*\]", "", clean(name))
    n = TAGS.sub("", n)
    if year_from_name(name):
        n = re.sub(r"(?:\s[-–]\s*|\s)(?:19|20)\d{2}\s*$", "", n)
    return re.sub(r"\s+", " ", n).strip(" -:")


TODO_SQL = ("from items i where i.removed_at is null and i.tmdb_try=0 and exists("
            "select 1 from profiles p where not exists(select 1 from hidden h where h.profile_id=p.id "
            "and h.kind=i.kind and h.cat_id=i.cat_id))")


def enrich_batch(limit=100):
    rows = Q(f"select i.id, i.kind, i.name {TODO_SQL} order by max(i.new_date,i.upd_date) desc limit {int(limit)}")
    con = db()
    done = 0
    for r in rows:
        title = tmdb_title(r["name"])
        best = None
        if norm(title):
            try:
                y = year_from_name(r["name"])
                path = "/search/movie" if r["kind"] == "vod" else "/search/tv"
                extra = ({"year": y} if r["kind"] == "vod" else {"first_air_date_year": y}) if y else {}
                res = tmdb(path, query=title, include_adult="false", **extra).get("results", [])
                if not res and extra:
                    res = tmdb(path, query=title, include_adult="false").get("results", [])
            except Exception:  # noqa: BLE001  (limiet of netwerk: later opnieuw, niet als geprobeerd markeren)
                time.sleep(30)
                break
            nt = norm(title)
            cands = [x for x in res if nt in (norm(x.get("title") or x.get("name") or ""),
                                              norm(x.get("original_title") or x.get("original_name") or ""))]
            best = max(cands, key=lambda x: x.get("popularity", 0)) if cands else None
        year = poster = rating = tid = None
        if best:
            tid = best.get("id")
            d = (best.get("release_date") or best.get("first_air_date") or "")[:4]
            year = d if d.isdigit() else None
            poster = f"https://image.tmdb.org/t/p/w342{best['poster_path']}" if best.get("poster_path") else None
            rating = fnum(best.get("vote_average")) or None
        con.execute("update items set tmdb_try=?, tmdb_id=?, "
                    "year=case when year='' and ? is not null then ? else year end, "
                    "poster=case when poster='' and ? is not null then ? else poster end, "
                    "rating=coalesce(rating,?) where id=?",
                    (int(time.time()), tid, year, year, poster, poster, rating, r["id"]))
        con.commit()
        done += 1
        time.sleep(0.12)
    con.close()
    return done


def enrich_loop():
    time.sleep(20)
    while True:
        try:
            n = enrich_batch() if tmdb_enabled() else 0
        except Exception:  # noqa: BLE001
            n = 0
        time.sleep(3 if n else 900)


# ---------- profielen ----------
def cur_profile():
    ap = getattr(g, "auth_profile", None)
    if ap is not None:  # met toegangscontrole bepaalt het token het profiel
        return ap
    slug = request.headers.get("X-Profile") or request.args.get("p") or request.cookies.get("profile")
    rows = Q("select * from profiles order by id")
    for r in rows:
        if r["slug"] == slug:
            return r
    return rows[0]


# ---------- toegangscontrole (optioneel; token per profiel) ----------
# Open blijft: de pagina zelf, de inlog, alles wat tv-apps met hun eigen inlog gebruiken (Xtream).
AUTH_OPEN = ("/api/login", "/api/auth", "/api/ext", "/api/setup", "/static/", "/manifest.webmanifest", "/sw.js", "/favicon.ico", "/icon",
             "/player_api.php", "/movie/", "/series/", "/live/", "/xmltv.php", "/get.php")


def auth_required():
    return cfg_get("auth_required") == "1"


def profile_for_token(tok):
    if not tok:
        return None
    for r in Q("select * from profiles"):
        if r["token"] and hmac.compare_digest(str(r["token"]), str(tok)):
            return r
    return None


def request_token():
    h = request.headers.get("Authorization", "")
    if h.lower().startswith("bearer "):
        return h[7:].strip()
    return request.headers.get("X-Token") or request.cookies.get("tok")


@app.before_request
def auth_gate():
    g.auth_profile = None
    p = request.path
    tp = profile_for_token(request_token())
    if tp is not None:
        g.auth_profile = tp
    if not auth_required() or p in ("/", "/app", "/app/") or any(p.startswith(x) for x in AUTH_OPEN):
        return None
    if tp is None:
        return jsonify(error="login", login=True), 401
    return None


def set_login_cookies(resp, prof):
    secure = request.headers.get("X-Forwarded-Proto", request.scheme) == "https"
    resp.set_cookie("tok", prof["token"], max_age=3650 * DAY, samesite="Lax", httponly=True, secure=secure)
    resp.set_cookie("profile", prof["slug"], max_age=3650 * DAY, samesite="Lax", secure=secure)
    return resp


_login_fail = {}


@app.post("/api/login")
def api_login():
    d = request.get_json(force=True, silent=True) or {}
    ip = request.headers.get("X-Real-IP") or request.remote_addr or "?"
    now = time.time()
    fails = [t for t in _login_fail.get(ip, []) if t > now - 600]
    if len(fails) >= 8:
        return jsonify(ok=False, error="Te veel pogingen, probeer het over een paar minuten opnieuw."), 429
    prof = profile_for_token(str(d.get("token") or "").strip())
    if prof is None:
        fails.append(now)
        _login_fail[ip] = fails
        return jsonify(ok=False, error="Onbekende toegangscode."), 401
    return set_login_cookies(jsonify(ok=True, slug=prof["slug"], name=prof["name"]), prof)


@app.get("/api/auth")
def api_auth_info():
    ok = g.auth_profile is not None
    out = dict(required=auth_required(), ok=ok or not auth_required())
    if ok:
        out["profile"] = g.auth_profile["slug"]
    return jsonify(out)


@app.post("/api/auth/required")
def api_auth_required():
    """Toegangscode verplicht aan/uit. Aanzetten kan alleen met een geldige code, zodat je jezelf niet buitensluit."""
    d = request.get_json(force=True, silent=True) or {}
    if d.get("on"):
        prof = g.auth_profile or cur_profile()
        cfg_set("auth_required", "1")
        return set_login_cookies(jsonify(ok=True), prof)
    cfg_set("auth_required", "0")
    return jsonify(ok=True)


@app.get("/api/auth/token")
def api_auth_token():
    p = cur_profile()
    return jsonify(slug=p["slug"], name=p["name"], token=p["token"], required=auth_required(), host=request.host)


@app.post("/api/auth/rotate")
def api_auth_rotate():
    p = cur_profile()
    new = secrets.token_urlsafe(24)
    X("update profiles set token=? where id=?", new, p["id"])
    p = Q("select * from profiles where id=?", p["id"])[0]
    return set_login_cookies(jsonify(ok=True, token=new), p)


# ---------- eerste installatie ----------
TV_PASS_RE = re.compile(r"[A-Za-z0-9]{4,32}")
_setup_lock = threading.Lock()


def setup_needed():
    return cfg_get("setup_done") != "1"


@app.get("/api/setup")
def api_setup_info():
    if not setup_needed():
        return jsonify(needed=False)
    return jsonify(needed=True, host=request.host, tv_pass=OUT_PASS, tv_pass_fixed=bool(os.environ.get("OUT_PASS")))


@app.post("/api/setup")
def api_setup():
    """Eenmalig: eerste profiel, tv-wachtwoord, abonnement en toegangscode. Daarna gesloten."""
    global OUT_PASS
    d = request.get_json(silent=True) or {}  # alleen echte JSON: een andere site kan dit niet ongemerkt versturen
    with _setup_lock:
        if not setup_needed():
            return jsonify(ok=False, error="De installatie is al afgerond."), 403
        name = str(d.get("name") or "").strip()[:30]
        tv = str(d.get("tv_pass") or "").strip()
        url, user = clean_url(d.get("url")), str(d.get("user") or "").strip()
        pw = str(d.get("pass") or "")
        if not name or not url or not user or not pw:
            return jsonify(ok=False, error="Vul profielnaam, server, gebruikersnaam en wachtwoord in."), 400
        if os.environ.get("OUT_PASS"):
            tv = OUT_PASS
        elif not TV_PASS_RE.fullmatch(tv):
            return jsonify(ok=False, error="Het tv-wachtwoord heeft 4 tot 32 letters of cijfers."), 400
        if d.get("lang") in LANGS:
            cfg_set("lang", d["lang"])
        first = Q("select id from profiles order by id")[0]["id"]
        X("update profiles set name=?, slug=? where id=?", name, slugify(name), first)
        set_tv_pass(tv)
        add_provider(d.get("provider_name"), url, user, pw, d.get("max_lines"))
        cfg_set("setup_done", "1")
        prof = Q("select * from profiles where id=?", first)[0]
        code = ""
        if d.get("require_code"):
            cfg_set("auth_required", "1")
            code = prof["token"]
        return set_login_cookies(jsonify(ok=True, user=prof["slug"], tv_pass=OUT_PASS, host=request.host, code=code), prof)


def set_tv_pass(tv):
    global OUT_PASS
    OUT_PASS = tv
    cfg_set("out_pass", tv)


@app.route("/api/lang", methods=["GET", "POST"])
def api_lang():
    """Taal voor alles wat de server zelf verstuurt: categorieën in de tv-app, gids en meldingen."""
    if request.method == "POST":
        new = str((request.get_json(silent=True) or {}).get("lang") or "")
        if new not in LANGS:
            return jsonify(ok=False), 400
        cfg_set("lang", new)
    return jsonify(ok=True, lang=cfg_get("lang", "nl"))


@app.post("/api/tvpass")
def api_tvpass():
    tv = str((request.get_json(force=True, silent=True) or {}).get("tv_pass") or "").strip()
    if os.environ.get("OUT_PASS"):
        return jsonify(ok=False, error="Het wachtwoord staat vast in de serverinstelling OUT_PASS.")
    if not TV_PASS_RE.fullmatch(tv):
        return jsonify(ok=False, error="Het tv-wachtwoord heeft 4 tot 32 letters of cijfers.")
    set_tv_pass(tv)
    return jsonify(ok=True)


# ---------- pincode op Beheer (optioneel) ----------
PIN_TTL = 3600
PIN_WRITE = ("/api/lang", "/api/providers", "/api/profiles", "/api/tmdb", "/api/tvpass", "/api/auth/required", "/api/auth/rotate", "/api/alerts",
             "/api/wa/", "/api/notify/", "/api/ha/", "/api/backup/", "/api/import", "/api/household/", "/api/hidden", "/api/versions/",
             "/api/seriesplus/", "/api/trakt/", "/api/viewers", "/api/livetv/provider", "/api/livetv/global", "/api/livetv/refresh",
             "/api/livetv/filmavond", "/api/livetv/dead")
PIN_FAMILY = ("/api/viewers/watch", "/api/trakt/lists/refresh")  # die horen bij gewoon gebruik
PIN_READ = ("/api/auth/token", "/api/backup/", "/api/export", "/api/notify/config", "/api/wa/")  # bevatten codes of wachtwoorden
_pin_fail = []


def pin_sig(expires):
    secret = cfg_get("cookie_secret")
    if not secret:
        secret = secrets.token_hex(32)
        cfg_set("cookie_secret", secret)
    return hmac.new(secret.encode(), f"{expires}:{cfg_get('beheer_pin')}".encode(), "sha256").hexdigest()


def pin_open():
    if not cfg_get("beheer_pin"):
        return True
    exp, _, sig = (request.cookies.get("beheer") or "").partition(".")
    return exp.isdigit() and int(exp) > time.time() and hmac.compare_digest(sig, pin_sig(exp))


def pin_cookie(resp):
    exp = str(int(time.time()) + PIN_TTL)
    resp.set_cookie("beheer", f"{exp}.{pin_sig(exp)}", max_age=PIN_TTL, samesite="Strict", httponly=True)
    return resp


@app.before_request
def pin_gate():
    p = request.path
    if request.method == "GET":
        guarded = p.startswith(PIN_READ)
    else:
        guarded = p.startswith(PIN_WRITE) and p not in PIN_FAMILY
    if guarded and not pin_open():
        return jsonify(ok=False, pin=True, error="Beheer is vergrendeld."), 403
    return None


@app.get("/api/pin")
def api_pin():
    return jsonify(set=bool(cfg_get("beheer_pin")), open=pin_open())


@app.post("/api/pin/unlock")
def api_pin_unlock():
    now = time.time()
    _pin_fail[:] = [t for t in _pin_fail if t > now - 600]
    if len(_pin_fail) >= 8:
        return jsonify(ok=False, error="Te veel pogingen, probeer het over een paar minuten opnieuw."), 429
    pin = str((request.get_json(silent=True) or {}).get("pin") or "")
    stored = cfg_get("beheer_pin")
    if stored and not check_password_hash(stored, pin):
        _pin_fail.append(now)
        return jsonify(ok=False, error="Onjuiste pincode.")  # geen 401: dat toont het toegangscodescherm
    return pin_cookie(jsonify(ok=True))


@app.post("/api/pin/lock")
def api_pin_lock():
    resp = jsonify(ok=True)
    resp.delete_cookie("beheer")
    return resp


@app.post("/api/pin/set")
def api_pin_set():
    if not pin_open():
        return jsonify(ok=False, pin=True, error="Beheer is vergrendeld."), 403
    pin = str((request.get_json(silent=True) or {}).get("pin") or "").strip()
    if pin and not re.fullmatch(r"[0-9]{4,12}", pin):
        return jsonify(ok=False, error="Een pincode heeft 4 tot 12 cijfers.")
    cfg_set("beheer_pin", generate_password_hash(pin) if pin else "")
    return pin_cookie(jsonify(ok=True))


def prof_order(p, kind=None):
    """Taalvolgorde van een profiel. Opslag: lijst (voor alles) of {"vod": [...], "series": [...]} (per soort)."""
    if p["lang_order"] is None:
        return ["NL"]
    try:
        v = json.loads(p["lang_order"])
        if isinstance(v, dict):
            v = v.get(kind) or v.get("vod") or v.get("series") or ["NL"]
        return [str(x).upper() for x in v]
    except (ValueError, TypeError):
        return ["NL"]


def profile_by_slug(slug):
    r = Q("select * from profiles where slug=?", slug)
    return r[0] if r else None


# ---------- items ----------
SD = "max(i.new_date, i.upd_date)"


def item_query(pid, kind, q="", cat=None, days=None, status=None, hide_seen=False, include_hidden=False,
               removed=False, order="new", limit=60, offset=0, extra="", extra_args=(), count=False, year=None, facet=None, lang=None, genre=None):
    w, a = [], []
    if kind and kind != "all":
        w.append("i.kind=?")
        a.append(kind)
    w.append("i.provider_id in (select id from providers where enabled=1)")
    for fn in EXT["item_filters"]:
        frag = fn(pid, kind)
        if frag and frag[0]:
            w.append(frag[0])
            a.extend(frag[1])
    if not removed:
        w.append("i.removed_at is null")
    for word in norm(q).split():
        w.append("i.norm like ?")
        a.append(f"%{word}%")
    if cat:
        w.append("i.cat_id=?")
        a.append(cat)
    elif not include_hidden:
        w.append("not exists(select 1 from hidden h where h.profile_id=? and h.kind=i.kind and h.cat_id=i.cat_id)")
        a.append(pid)
    langs = [x for x in (lang or "").split(",") if x]
    if langs:
        w.append(f"i.lang in ({','.join('?' * len(langs))})")
        a.extend(langs)
    if year:
        w.append("i.year=?")
        a.append(str(year))
    if genre:  # TMDB-genres staan als |Actie|Thriller| in hh_meta (features/household.py)
        w.append("exists(select 1 from hh_meta gm where gm.kind=i.kind and gm.tmdb_id=i.tmdb_id and gm.genres like ?)")
        a.append(f"%|{genre}|%")
    if facet == "year":
        w.append("i.year<>''")
    if days:
        w.append(f"{SD}>=?")
        t = time.localtime()
        midnight = int(time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 0, 0, 0, 0, 0, -1)))
        a.append(midnight - (int(days) - 1) * DAY)
    if status == "unseen":
        w.append("s.status is null")
    elif status in ("want", "bezig"):
        w.append("(s.status=? or exists(select 1 from state_extra x where x.profile_id=? and x.kind=i.kind "
                 "and x.ext_id=i.ext_id and x.status=?))")
        a.extend([status, pid, status])
    elif status in ("seen", "ignore"):
        w.append("s.status=?")
        a.append(status)
    else:
        w.append("coalesce(s.status,'')<>'ignore'")
    if hide_seen:
        w.append("coalesce(s.status,'')<>'seen'")
    if extra:
        w.append(extra)
        a.extend(extra_args)
    frm = "from items i left join state s on s.profile_id=? and s.kind=i.kind and s.ext_id=i.ext_id"
    where = " where " + " and ".join(w) if w else ""
    if count:
        return f"select count(*) {frm}{where}", [pid] + a
    if facet == "cat":
        return (f"select i.cat_id id, max(i.cat_name) name, count(*) n {frm}{where} "
                f"group by i.cat_id order by lower(max(i.cat_name))"), [pid] + a
    if facet == "lang":
        return f"select i.lang id, count(*) n {frm}{where} group by i.lang order by n desc", [pid] + a
    if facet == "genre":
        return (f"select gm.genres id, count(*) n {frm} join hh_meta gm on gm.kind=i.kind and gm.tmdb_id=i.tmdb_id "
                f"and gm.genres<>''{where} group by gm.genres"), [pid] + a
    if facet == "year":
        return f"select i.year id, count(*) n {frm}{where} group by i.year order by i.year desc", [pid] + a
    orders = {"new": f"{SD} desc, i.year desc, i.name", "name": "i.norm", "rating": "coalesce(i.rating,0) desc, i.name",
              "year": "i.year desc, i.name"}
    sql = f"select i.*, s.status status, {SD} sd {frm}{where} order by {orders.get(order, orders['new'])}"
    if limit:
        sql += f" limit {int(limit)} offset {int(offset)}"
    return sql, [pid] + a


def fetch_items(*args, **kw):
    sql, a = item_query(*args, **kw)
    return Q(sql, *a)


def jitem(r):
    now = int(time.time())
    out = dict(id=r["id"], kind=r["kind"], ext_id=r["ext_id"], name=r["name"], cat=r["cat_name"], cat_id=r["cat_id"],
                year=r["year"], rating=r["rating"], status=r["status"], date=r["sd"], first_seen=r["first_seen"],
                is_new=bool(r["new_date"] and r["new_date"] >= now - 7 * DAY),
                upd=bool(r["kind"] == "series" and r["upd_date"] and r["upd_date"] >= now - 7 * DAY
                         and r["new_date"] < r["upd_date"]),
                removed=r["removed_at"], poster=bool(r["poster"]), provider=prov_name(r["provider_id"]))
    for fn in EXT["jitem"]:
        try:
            out.update(fn(r) or {})
        except Exception:  # noqa: BLE001
            pass
    return out


def ensure_details(r):
    now = int(time.time())
    stale = (not r["details"] or r["details_at"] < now - 7 * DAY
             or (r["kind"] == "series" and (r["upd_date"] or 0) > r["details_at"]))
    if not stale:
        return json.loads(r["details"])
    prov = prov_get(r["provider_id"] or 1)
    if not prov:
        return json.loads(r["details"]) if r["details"] else {}
    raw = str(int(r["ext_id"]) - prov["base"]) if r["ext_id"].isdigit() else r["ext_id"]
    try:
        d = api(prov, "get_vod_info", vod_id=raw) if r["kind"] == "vod" else api(prov, "get_series_info", series_id=raw)
    except Exception:  # noqa: BLE001
        return json.loads(r["details"]) if r["details"] else {}
    con = db()
    con.execute("update items set details=?, details_at=? where id=?", (json.dumps(d), now, r["id"]))
    if r["kind"] == "series":
        eps = d.get("episodes") or {}
        groups = eps.values() if isinstance(eps, dict) else eps
        for grp in groups:
            for e in (grp if isinstance(grp, list) else [grp]):
                con.execute("insert or replace into eps values(?,?,?,?,?)",
                            (nsid(prov["base"], e.get("id")), r["ext_id"], inum(e.get("season")), inum(e.get("episode_num")),
                             e.get("title") or ""))
    con.commit()
    con.close()
    return d


# ---------- zoeklijst met alarm ----------
ALERT_URL = os.environ.get("N8N_ALERT_URL", "")


def alert_url():
    r = Q("select v from meta where k='alert_url'")
    return (r[0]["v"] if r and r[0]["v"] else ALERT_URL)


def norm_phone(v):
    d = re.sub(r"\D", "", v or "")
    if d.startswith("00"):
        d = d[2:]
    elif d.startswith("0"):
        d = "31" + d[1:]
    return d


PSEUDO = "99900"  # nep-nummer voor profielen zonder telefoon die toch een ander kanaal gebruiken


def wa_mode():
    """'evolution', 'webhook' of 'off'. Zonder keuze: webhook (bestaande installaties met N8N_ALERT_URL)."""
    m = cfg_get("wa_mode")
    return m if m in ("evolution", "webhook", "off") else "webhook"


def wa_ready():
    m = wa_mode()
    if m == "evolution":
        return bool(cfg_get("wa_url") and cfg_get("wa_instance") and cfg_get("wa_key"))
    return m == "webhook" and bool(alert_url())


def wa_dest(prof):
    """'own' (eigen nummer) of 'group'. Zonder keuze: de groep als die er is."""
    d = cfg_get(f"wa_dest_{prof['id']}")
    grp = cfg_get("alert_group")
    if d not in ("own", "group"):
        return "group" if grp else "own"
    return d if grp else "own"


def wa_target(prof):
    if wa_dest(prof) == "group":
        return cfg_get("alert_group")
    ph = str(prof["phone"] or "")
    return "" if ph.startswith(PSEUDO) else ph


def wa_send(to, text):
    """Verstuurt een WhatsApp-bericht. Geeft (ok, fout); de fout bevat nooit adressen of sleutels."""
    if not wa_ready():
        return False, "WhatsApp is niet ingesteld"
    if not to:
        return False, "geen nummer of groep"
    try:
        if wa_mode() == "evolution":
            r = requests.post(f"{cfg_get('wa_url').rstrip('/')}/message/sendText/{quote(cfg_get('wa_instance'), safe='')}",
                              headers={"apikey": cfg_get("wa_key"), "Connection": "close"},
                              json={"number": to, "text": text}, timeout=20)
        else:
            r = requests.post(alert_url(), json={"to": to, "text": text}, timeout=20, headers={"Connection": "close"})
        ok = r.status_code < 300
        return ok, "" if ok else f"HTTP {r.status_code}"
    except Exception as e:  # noqa: BLE001  (geen details: de URL kan een geheim pad bevatten)
        return False, type(e).__name__


def send_alert(prof, text):
    """Stuurt een melding aan een profiel, via het kanaal dat daar gekozen is. Geeft True bij succes."""
    for fn in EXT["senders"]:
        res = fn(prof, text)
        if res is not None:
            return bool(res)
    ok, err = wa_send(wa_target(prof), text)
    X("insert or replace into meta values('alert_err',?)", err)
    return ok


def dest_key(prof):
    """Waar een melding van dit profiel aankomt (om dubbele berichten te voorkomen); None = nergens."""
    fn = EXT.get("dest_key")
    if fn:
        return fn[0](prof)
    t = wa_target(prof)
    return ("whatsapp", t) if t else None


def watch_matches(w, limit=None):
    return fetch_items(w["profile_id"], w["kind"], q=w["q"], year=w["year"] or None, hide_seen=True,
                       limit=limit, order="new")


def fmt_item(r):
    kind = L("serie" if r["kind"] == "series" else "film")
    y = f" ({r['year']})" if r["year"] and r["year"] not in r["name"] else ""
    return f"• {clean(r['name'])}{y} · {kind} · {r['cat_name']}"


def check_watches():
    now = int(time.time())
    per = {}
    for w in Q("select * from watch where active=1"):
        done = {r[0] for r in Q("select item_id from watch_hits where watch_id=?", w["id"])}
        new = [r for r in watch_matches(w) if r["id"] not in done]
        if new:
            per.setdefault(w["profile_id"], []).append((w, new))
    for pid, lst in per.items():
        prof = Q("select * from profiles where id=?", pid)[0]
        lines = []
        for w, new in lst:
            lines.append(L("🔔 Zoeklijst \"{}\":", w["q"]))
            lines += [fmt_item(r) for r in new[:8]]
            if len(new) > 8:
                lines.append(L("… en {} meer", len(new) - 8))
        if send_alert(prof, L("📺 Nieuw bij je provider") + "\n" + "\n".join(lines)):
            con = db()
            con.executemany("insert or ignore into watch_hits values(?,?,?)",
                            [(w["id"], r["id"], now) for w, new in lst for r in new])
            con.commit()
            con.close()


def _acc_expired(ui, now):
    exp = inum(ui.get("exp_date")) if ui else 0
    return bool(ui) and ((exp and exp <= now) or str(ui.get("status") or "").lower() == "expired"), exp


def _alert_all(txt):
    targets = {}
    for p in Q("select * from profiles order by id"):
        k = dest_key(p)
        if k:
            targets.setdefault(k, p)
    return all([send_alert(p, txt) for p in targets.values()]) if targets else True


def auto_expire():
    """Zet een abonnement uit zodra de provider het als verlopen meldt; zet het weer aan na verlenging."""
    now = int(time.time())
    for pv in provs():
        acc = Q("select v from meta where k=?", f"account_{pv['id']}")
        try:
            ui = json.loads(acc[0]["v"]) if acc else {}
        except ValueError:
            continue
        gone, exp = _acc_expired(ui, now)
        if not gone:
            continue
        X("update providers set enabled=0 where id=?", pv["id"])
        X("insert or replace into meta values(?,?)", f"autooff_{pv['id']}", str(exp))
        key = f"autooff_alert_{pv['id']}_{exp}"
        if not Q("select 1 from meta where k=?", key):
            when = time.strftime("%d-%m-%Y", time.localtime(exp)) if exp else ""
            if _alert_all(L("⛔ Je IPTV-abonnement \"{}\" is verlopen ({}) en is automatisch uitgezet. Verleng je het, dan gaat het vanzelf weer aan.",
                            pv["name"], when)):
                X("insert or replace into meta values(?,?)", key, "1")
    for pv in provs(enabled=False):  # automatisch uitgezet: kijk of het is verlengd
        if pv["enabled"] or not Q("select 1 from meta where k=?", f"autooff_{pv['id']}"):
            continue
        try:
            ui = api(pv).get("user_info", {})
        except Exception:  # noqa: BLE001
            continue
        X("insert or replace into meta values(?,?)", f"account_{pv['id']}", json.dumps(ui))
        gone, _ = _acc_expired(ui, now)
        if not gone and ui:
            X("update providers set enabled=1 where id=?", pv["id"])
            X("delete from meta where k=?", f"autooff_{pv['id']}")
            _alert_all(L("✅ Je IPTV-abonnement \"{}\" is verlengd en staat weer aan.", pv["name"]))


def check_expiry():
    now = int(time.time())
    targets = {}
    for p in Q("select * from profiles order by id"):
        k = dest_key(p)
        if k:
            targets.setdefault(k, p)
    if not targets:
        return
    for pv in provs():
        acc = Q("select v from meta where k=?", f"account_{pv['id']}")
        exp = inum(json.loads(acc[0]["v"]).get("exp_date")) if acc else 0
        if not exp:
            continue
        days = (exp - now) // DAY
        for thr in (14, 3):
            key = f"exp_{pv['id']}_{exp}_{thr}"
            if days <= thr and not Q("select 1 from meta where k=?", key):
                txt = L("⏰ Je IPTV-abonnement \"{}\" loopt over {} dagen af ({}).", pv["name"], max(days, 0),
                        time.strftime("%d-%m-%Y", time.localtime(exp)))
                if all([send_alert(p, txt) for p in targets.values()]):
                    X("insert or replace into meta values(?,?)", key, "1")
                break


def maybe_digest():
    lt = time.localtime()
    today = time.strftime("%Y-%m-%d", lt)
    if lt.tm_hour < 8 or Q("select 1 from meta where k='digest_date' and v=?", today):
        return
    now = int(time.time())
    for p in Q("select * from profiles where digest=1"):
        lines = []
        for kind, nm in (("vod", "films"), ("series", "series")):
            rows = fetch_items(p["id"], kind, limit=None, hide_seen=True, order="rating",
                               extra=f"{SD}>=?", extra_args=(now - DAY,))
            rows = dedupe(rows)
            if rows:
                lines.append(L("• {} nieuwe {}; beste: {}", len(rows), L(nm), ", ".join(clean(r["name"]) for r in rows[:3])))
        if lines:
            send_alert(p, L("📺 Nieuw in de afgelopen 24 uur") + "\n" + "\n".join(lines))
    X("insert or replace into meta values('digest_date',?)", today)


def _hooks(name, *a):
    for fn in EXT[name]:
        try:
            fn(*a)
        except Exception:  # noqa: BLE001  (een haak mag het afspelen/opslaan nooit blokkeren)
            pass


def cfg_get(k, default=""):
    r = Q("select v from meta where k=?", k)
    return r[0]["v"] if r else default


lang.setup(lambda: cfg_get("lang", "nl"))


def cfg_set(k, v):
    X("insert or replace into meta values(?,?)", k, str(v))


@app.get("/api/ext")
def api_ext():
    d = Path(app.static_folder) / "ext"
    return jsonify(scripts=[f"/static/ext/{f.name}" for f in sorted(d.glob("*.js"))] if d.exists() else [])


@app.get("/api/alerts")
def api_alerts_get():
    return jsonify(group=bool(cfg_get("alert_group")), group_id=cfg_get("alert_group"), group_name=cfg_get("alert_group_name"), url_set=bool(alert_url()), source="db" if cfg_get("alert_url") else ("env" if ALERT_URL else "none"))


@app.post("/api/alerts")
def api_alerts_set():
    d = request.get_json(force=True)
    if "group" in d:
        if d["group"]:
            cfg_set("alert_group", d["group"].strip())
            cfg_set("alert_group_name", (d.get("name") or "").strip())
        else:
            X("delete from meta where k in ('alert_group','alert_group_name')")
        return jsonify(ok=True)
    if d.get("clear"):
        X("delete from meta where k='alert_url'")
    elif (d.get("url") or "").startswith(("http://", "https://")):
        cfg_set("alert_url", d["url"].strip())
    else:
        abort(400)
    return jsonify(ok=True)


@app.get("/api/wa/config")
def api_wa_get():
    profs = Q("select * from profiles order by id")
    return jsonify(mode=wa_mode(), ready=wa_ready(), url=cfg_get("wa_url"), instance=cfg_get("wa_instance"),
                   key_set=bool(cfg_get("wa_key")), webhook_set=bool(alert_url()), webhook_env=bool(ALERT_URL and not cfg_get("alert_url")),
                   group_id=cfg_get("alert_group"), group_name=cfg_get("alert_group_name"),
                   dest={str(p["id"]): wa_dest(p) for p in profs})


@app.post("/api/wa/config")
def api_wa_set():
    d = request.get_json(force=True) or {}
    if d.get("mode") in ("evolution", "webhook", "off"):
        cfg_set("wa_mode", d["mode"])
    for field in ("url", "webhook"):
        v = str(d.get(field) or "").strip()
        if v and not v.startswith(("http://", "https://")):
            return jsonify(ok=False, error="Een adres begint met http:// of https://"), 400
    url = str(d.get("url") or "").strip().rstrip("/")
    key = str(d.get("key") or "").strip()
    if url and url != cfg_get("wa_url"):
        cfg_set("wa_url", url)
        if not key:  # een opgeslagen sleutel nooit naar een ander adres sturen
            X("delete from meta where k='wa_key'")
    if key:
        cfg_set("wa_key", key)
    if "instance" in d:
        cfg_set("wa_instance", str(d["instance"]).strip())
    if str(d.get("webhook") or "").strip():
        cfg_set("alert_url", d["webhook"].strip())
    return jsonify(ok=True, ready=wa_ready())


@app.get("/api/wa/groups")
def api_wa_groups():
    if wa_mode() != "evolution" or not wa_ready():
        return jsonify(ok=False, error="Sla eerst de Evolution-koppeling op.")
    try:
        r = requests.get(f"{cfg_get('wa_url').rstrip('/')}/group/fetchAllGroups/{quote(cfg_get('wa_instance'), safe='')}",
                         params={"getParticipants": "false"}, headers={"apikey": cfg_get("wa_key"), "Connection": "close"}, timeout=40)
        if r.status_code >= 300:
            return jsonify(ok=False, error=f"HTTP {r.status_code}")
        groups = sorted(({"id": g["id"], "name": str(g.get("subject") or g["id"])} for g in r.json()), key=lambda g: g["name"].lower())
    except Exception as e:  # noqa: BLE001
        return jsonify(ok=False, error=type(e).__name__)
    return jsonify(ok=True, groups=groups)


@app.post("/api/wa/test")
def api_wa_test():
    d = request.get_json(force=True, silent=True) or {}
    to = cfg_get("alert_group") if d.get("group") else norm_phone(str(d.get("phone") or ""))
    ok, err = wa_send(to, L("📺 Testbericht van Couchlist: WhatsApp werkt."))
    return jsonify(ok=ok, error=err)


def load_ext():
    import importlib
    core = sys.modules[__name__]
    (Path(__file__).parent / "features").mkdir(exist_ok=True)
    sys.path.insert(0, str(Path(__file__).parent))
    for f in sorted((Path(__file__).parent / "features").glob("*.py")):
        if f.name.startswith("_"):
            continue
        try:
            importlib.import_module(f"features.{f.stem}").register(core)
        except Exception as e:  # noqa: BLE001  (een kapotte module mag de app niet stoppen)
            print(f"[ext] {f.name} niet geladen: {type(e).__name__}: {e}", flush=True)


# ---------- web-API ----------
@app.get("/")
def index():
    return send_file("static/index.html")


@app.get("/app", strict_slashes=False)
def mobile_app():
    r = send_file("static/app/index.html")
    r.headers["Cache-Control"] = "no-cache"
    return r


@app.get("/manifest.webmanifest")
def pwa_manifest():
    return send_file("static/manifest.webmanifest", mimetype="application/manifest+json")


@app.get("/sw.js")
def pwa_sw():
    r = send_file("static/sw.js", mimetype="application/javascript")
    r.headers["Service-Worker-Allowed"] = "/"
    r.headers["Cache-Control"] = "no-cache"
    return r


@app.get("/api/meta")
def api_meta():
    p = cur_profile()
    now = int(time.time())
    hidden = {(r["kind"], r["cat_id"]) for r in Q("select kind,cat_id from hidden where profile_id=?", p["id"])}
    cats = {}
    for k in KINDS:
        rows = Q(f"select i.cat_id id, coalesce(c.name,i.cat_name) name, count(*) n, "
                 f"sum(case when {SD}>=? then 1 else 0 end) new7 from items i "
                 f"left join cats c on c.kind=i.kind and c.cat_id=i.cat_id "
                 f"where i.kind=? and i.removed_at is null group by i.cat_id order by name", now - 7 * DAY, k)
        cats[k] = [dict(id=r["id"], name=r["name"], n=r["n"], new7=r["new7"] or 0,
                        hidden=(k, r["id"]) in hidden) for r in rows]
    runs = Q("select * from runs order by id desc limit 12")
    last = Q("select v from meta where k='last_sync'")
    acc = Q("select v from meta where k='account_1'")
    pn = {r["id"]: r["name"] for r in Q("select id,name from providers")}
    for r in runs:
        pass
    return jsonify(
        configured=bool(provs()), kinds=KINDS, profile=dict(p),
        profiles=[dict(r) for r in Q("select * from profiles order by id")], cats=cats,
        syncing=sync_lock.locked(), deferred=bool(Q("select 1 from meta where k='deferred'")), last_sync=int(last[0]["v"]) if last else None,
        next_sync=(int(last[0]["v"]) + int(INTERVAL)) if last else None,
        account=json.loads(acc[0]["v"]) if acc else {}, runs=[dict(r, provider=pn.get(r["provider_id"], "")) for r in runs],
        out_pass=OUT_PASS, host=request.host, alerts=bool(wa_ready() or EXT["senders"]),
        tmdb=dict(enabled=tmdb_enabled(), source=tmdb_cfg()[2], todo=Q(f"select count(*) {TODO_SQL}")[0][0] if tmdb_enabled() else 0))


@app.get("/api/items")
def api_items():
    p = cur_profile()
    a = request.args
    kw = dict(q=a.get("q", ""), cat=a.get("cat") or None, days=a.get("days") or None, status=a.get("status") or None,
              year=a.get("year") or None, lang=a.get("lang") or None, genre=a.get("genre") or None, order=a.get("order", "new"), removed=a.get("removed") == "1", hide_seen=a.get("hide_seen") == "1")
    per = min(int(a.get("per", 60)), 2000)
    off = int(a.get("offset", 0))
    kind = a.get("kind", "all")
    if kw["status"] in PRIO:
        # Een markering geldt voor alle versies van een titel; in de lijst hoort hij maar één keer.
        rows = dedupe(fetch_items(p["id"], kind, limit=None, **kw))
        total, rows = len(rows), rows[off:off + per]
    else:
        rows = fetch_items(p["id"], kind, limit=per, offset=off, **kw)
        csql, ca = item_query(p["id"], kind, count=True, **kw)
        total = Q(csql, *ca)[0][0]
    return jsonify(items=[jitem(r) for r in rows], total=total)


@app.get("/api/facets")
def api_facets():
    """Welke categorieën/jaren komen nog voor bij de huidige filters (zonder het filter zelf)."""
    p = cur_profile()
    a = request.args
    kw = dict(q=a.get("q", ""), cat=a.get("cat") or None, status=a.get("status") or None,
              hide_seen=a.get("hide_seen") == "1", year=a.get("year") or None, days=a.get("days") or None,
              lang=None if a.get("facet") == "lang" else (a.get("lang") or None),
              genre=None if a.get("facet") == "genre" else (a.get("genre") or None))
    sql, args = item_query(p["id"], a.get("kind", "all"), facet=a.get("facet", "cat"), **kw)
    try:
        rows = [dict(r) for r in Q(sql, *args)]
    except Exception:  # noqa: BLE001  (genre-tabel ontbreekt als de module household uit staat)
        if a.get("facet") != "genre":
            raise
        rows = []
    if a.get("facet") == "genre":  # |Actie|Thriller| splitsen en per genre optellen
        cnt = {}
        for r in rows:
            for gname in [x for x in (r["id"] or "").split("|") if x]:
                cnt[gname] = cnt.get(gname, 0) + r["n"]
        rows = [dict(id=k, n=v) for k, v in sorted(cnt.items(), key=lambda kv: kv[0].lower())]
    return jsonify(rows=rows)


PRIO = ("seen", "bezig", "want", "ignore")


def series_ep_ids(r):
    d = ensure_details(r)
    base = (prov_get(r["provider_id"] or 1) or {"base": 0})["base"]
    eps = d.get("episodes") or {}
    ids = []
    for s, lst in (eps.items() if isinstance(eps, dict) else enumerate(eps, 1)):
        for e in (lst if isinstance(lst, list) else [lst]):
            if e.get("id") is not None:
                ids.append(nsid(base, e.get("id")))
    return ids


@app.post("/api/state")
def api_state():
    p = cur_profile()
    d = request.get_json(force=True)
    kind, ext = d["kind"], str(d["ext_id"])
    now = int(time.time())
    con = db()
    cur = con.execute("select status from state where profile_id=? and kind=? and ext_id=?", (p["id"], kind, ext)).fetchone()
    prev = {r[0] for r in con.execute("select status from state_extra where profile_id=? and kind=? and ext_id=?",
                                      (p["id"], kind, ext))}
    if cur and cur[0]:
        prev.add(cur[0])
    prev_list = [x for x in PRIO if x in prev]
    if isinstance(d.get("set"), list) or d.get("toggle") in PRIO:
        # statussen mogen samen actief zijn (gezien + mijn lijst); 'negeer' sluit de rest uit
        t = d.get("toggle")
        act = set(prev)
        if isinstance(d.get("set"), list):  # ongedaan maken: precies deze statussen terug
            act = {x for x in d["set"] if x in PRIO}
        elif t in act:
            act.discard(t)
        elif t == "ignore":
            act = {"ignore"}
        else:
            act.discard("ignore")
            if t == "seen":
                act.discard("bezig")
            act.add(t)
        order = [x for x in PRIO if x in act]
        st = order[0] if order else None
        con.execute("delete from state_extra where profile_id=? and kind=? and ext_id=?", (p["id"], kind, ext))
        for x in order[1:]:
            con.execute("insert into state_extra values(?,?,?,?)", (p["id"], kind, ext, x))
        newly_seen = "seen" in act and "seen" not in prev
        unseen = "seen" in prev and "seen" not in act and (t == "seen" or isinstance(d.get("set"), list))
    else:
        unseen = False
        st = d.get("status") if d.get("status") in PRIO else None
        con.execute("delete from state_extra where profile_id=? and kind=? and ext_id=?", (p["id"], kind, ext))
        newly_seen = st == "seen"
    if st:
        con.execute("insert or replace into state values(?,?,?,?,?)", (p["id"], kind, ext, st, now))
    else:
        con.execute("delete from state where profile_id=? and kind=? and ext_id=?", (p["id"], kind, ext))
    con.commit()
    con.close()
    _hooks("state", p, kind, ext, st)
    undo_key = f"seenundo:{p['id']}:{ext}"
    if kind == "series" and unseen:
        row = Q("select v from meta where k=?", undo_key)
        ids = json.loads(row[0][0]) if row else []
        con = db()
        for ep in ids:
            con.execute("delete from state where profile_id=? and kind='ep' and ext_id=?", (p["id"], ep))
        con.execute("delete from meta where k=?", (undo_key,))
        con.commit()
        con.close()
        for ep in ids:
            _hooks("state", p, "ep", ep, None)
    if kind == "series" and newly_seen:  # hele serie gezien -> alle afleveringen van alle seizoenen
        try:
            it = Q("select * from items where kind='series' and ext_id=? limit 1", ext)
            ids = series_ep_ids(it[0]) if it else []
            con = db()
            new = [ep for ep in ids if not con.execute(
                "select 1 from state where profile_id=? and kind='ep' and ext_id=? and status='seen'", (p["id"], ep)).fetchone()]
            for ep in new:
                con.execute("insert or replace into state values(?,?,?,?,?)", (p["id"], "ep", ep, "seen", now))
            if new:
                con.execute("insert or replace into meta values(?,?)", (undo_key, json.dumps(new)))
            con.commit()
            con.close()
            for ep in new:  # haken pas na de commit, anders blokkeren ze op deze schrijfvergrendeling
                _hooks("state", p, "ep", ep, "seen")
        except Exception:  # noqa: BLE001
            pass
    return jsonify(ok=True, prev=prev_list)


@app.post("/api/episodes")
def api_episodes():
    p = cur_profile()
    d = request.get_json(force=True)
    con = db()
    ids = [str(x) for x in d.get("ids", [])]
    for ep in ids:
        if d.get("status") == "seen":
            con.execute("insert or replace into state values(?,?,?,?,?)", (p["id"], "ep", ep, "seen", int(time.time())))
        else:
            con.execute("delete from state where profile_id=? and kind='ep' and ext_id=?", (p["id"], ep))
    con.commit()
    con.close()
    for ep in ids:  # haken na de commit (anders blokkeren ze op de schrijfvergrendeling)
        _hooks("state", p, "ep", ep, "seen" if d.get("status") == "seen" else None)
    return jsonify(ok=True)


@app.post("/api/hidden")
def api_hidden():
    p = cur_profile()
    d = request.get_json(force=True)
    ids = [str(x) for x in (d.get("cat_ids") or [d.get("cat_id")])]
    con = db()
    for cid in ids:
        if d.get("hidden"):
            con.execute("insert or ignore into hidden values(?,?,?)", (p["id"], d["kind"], cid))
        else:
            con.execute("delete from hidden where profile_id=? and kind=? and cat_id=?", (p["id"], d["kind"], cid))
    con.commit()
    con.close()
    return jsonify(ok=True)


@app.get("/api/item/<int:iid>")
def api_item(iid):
    p = cur_profile()
    rows = Q(f"select i.*, s.status status, {SD} sd from items i left join state s on s.profile_id=? "
             f"and s.kind=i.kind and s.ext_id=i.ext_id where i.id=?", p["id"], iid)
    if not rows:
        abort(404)
    r = rows[0]
    d = ensure_details(r)
    info = d.get("info") or {}
    out = jitem(r)
    out["extra"] = [x["status"] for x in Q("select status from state_extra where profile_id=? and kind=? and ext_id=?",
                                           p["id"], r["kind"], r["ext_id"])]
    try:
        rt = Q("select stars from ratings where profile_id=? and kind=? and ext_id=?", p["id"], r["kind"], r["ext_id"])
        out["stars"] = rt[0]["stars"] if rt else 0
    except sqlite3.OperationalError:
        out["stars"] = 0
    out["info"] = {k: info.get(k) for k in ("plot", "genre", "cast", "director", "duration", "releasedate",
                                            "releaseDate", "youtube_trailer", "episode_run_time", "country") if info.get(k)}
    if r["kind"] == "series":
        seen = {x["ext_id"] for x in Q("select ext_id from state where profile_id=? and kind='ep' and status='seen'", p["id"])}
        seasons = {}
        base = (prov_get(r["provider_id"] or 1) or {"base": 0})["base"]
        eps = d.get("episodes") or {}
        groups = eps.items() if isinstance(eps, dict) else enumerate(eps, 1)
        for s, lst in groups:
            for e in (lst if isinstance(lst, list) else [lst]):
                seasons.setdefault(str(e.get("season") or s), []).append(
                    dict(id=nsid(base, e.get("id")), num=inum(e.get("episode_num")), title=e.get("title") or "",
                         seen=nsid(base, e.get("id")) in seen))
        out["seasons"] = {k: sorted(v, key=lambda e: e["num"]) for k, v in sorted(seasons.items(), key=lambda kv: inum(kv[0]))}
    return jsonify(out)


@app.post("/api/select")
def api_select():
    slug = request.get_json(force=True).get("slug")
    if not profile_by_slug(slug):
        abort(404)
    resp = jsonify(ok=True)
    resp.set_cookie("profile", slug, max_age=10 * 365 * DAY, samesite="Lax")
    return resp


@app.post("/api/profiles")
def api_profiles_new():
    d = request.get_json(force=True)
    name = (d.get("name") or "").strip()
    if not name:
        abort(400)
    slug, n = slugify(name), 1
    while profile_by_slug(slug):
        n += 1
        slug = f"{slugify(name)}{n}"
    pid = X("insert into profiles(slug,name,token) values(?,?,?)", slug, name, secrets.token_urlsafe(24)).lastrowid
    src = d.get("copy_from")
    if src:
        X("insert or ignore into hidden select ?,kind,cat_id from hidden where profile_id=?", pid, int(src))
        X("update profiles set lang_order=(select lang_order from profiles where id=?) where id=?", int(src), pid)
    return jsonify(ok=True, slug=slug)


@app.post("/api/profiles/<int:pid>")
def api_profile_edit(pid):
    d = request.get_json(force=True)
    if "hide_seen" in d:
        X("update profiles set hide_seen=? where id=?", 1 if d["hide_seen"] else 0, pid)
    if "clean" in d:
        X("update profiles set clean=? where id=?", 1 if d["clean"] else 0, pid)
    if "digest" in d:
        X("update profiles set digest=? where id=?", 1 if d["digest"] else 0, pid)
    if "phone" in d:
        X("update profiles set phone=? where id=?", norm_phone(d["phone"]), pid)
    if isinstance(d.get("lang_order"), list):
        new = [str(x).upper() for x in d["lang_order"]]
        kd = d.get("kind")
        if kd in ("vod", "series"):  # volgorde alleen voor films of alleen voor series
            r = Q("select * from profiles where id=?", pid)
            cur = {k: prof_order(r[0], k) for k in ("vod", "series")} if r else {}
            cur[kd] = new
            X("update profiles set lang_order=? where id=?", json.dumps(cur), pid)
        else:
            X("update profiles set lang_order=? where id=?", json.dumps(new), pid)
    if d.get("name"):
        X("update profiles set name=? where id=?", d["name"].strip(), pid)
    return jsonify(ok=True)


@app.delete("/api/profiles/<int:pid>")
def api_profile_del(pid):
    if Q("select count(*) from profiles")[0][0] < 2:
        abort(400)
    for t in ("state", "hidden", "plays"):
        X(f"delete from {t} where profile_id=?", pid)
    X("delete from profiles where id=?", pid)
    return jsonify(ok=True)


@app.post("/api/refresh")
def api_refresh():
    wake.set()
    return jsonify(ok=True)


# ---------- abonnementen & TMDB-instellingen ----------
def prov_json(r):
    acc = Q("select v from meta where k=?", f"account_{r['id']}")
    ui = json.loads(acc[0]["v"]) if acc else {}
    last = Q("select v from meta where k=?", f"last_{r['id']}")
    lastrun = Q("select ok,error from runs where provider_id=? order by id desc limit 1", r["id"])
    err = Q("select v from meta where k=?", f"err_{r['id']}")
    counts = {k: Q("select count(*) from items where provider_id=? and kind=? and removed_at is null", r["id"], k)[0][0]
              for k in ("vod", "series")}
    e = (lastrun[0]["error"] if lastrun and not lastrun[0]["ok"] else "") or (err[0]["v"] if err else "")
    return dict(id=r["id"], name=r["name"], url=r["url"], user=r["user"], has_pass=bool(r["pass"]),
                max_lines=r["max_lines"] or 1, reported_lines=inum(ui.get("max_connections")) or None,
                enabled=bool(r["enabled"]), status=ui.get("status") or "", exp_date=str(ui.get("exp_date") or ""),
                active_cons=inum(ui.get("active_cons")) if ui else None,
                last_sync=int(last[0]["v"]) if last else None, last_error=e, counts=counts)


@app.get("/api/providers")
def api_providers():
    return jsonify(providers=[prov_json(r) for r in provs(False)],
                   tmdb=dict(enabled=tmdb_enabled(), source=tmdb_cfg()[2],
                             todo=Q(f"select count(*) {TODO_SQL}")[0][0] if tmdb_enabled() else 0))


def clean_url(u):
    u = (u or "").strip().rstrip("/")
    if u and not re.match(r"^https?://", u):
        u = "http://" + u
    return u


@app.post("/api/providers")
def api_prov_new():
    d = request.get_json(force=True)
    url, user = clean_url(d.get("url")), (d.get("user") or "").strip()
    if not url or not user or not d.get("pass"):
        abort(400)
    nid = add_provider(d.get("name"), url, user, d["pass"], d.get("max_lines"), d.get("enabled") is not False)
    return jsonify(ok=True, id=nid)


def add_provider(name, url, user, pw, max_lines=1, enabled=True):
    ml = max(1, min(20, inum(max_lines) or 1))
    nid = Q("select coalesce(max(id),0)+1 from providers")[0][0]
    base = 0 if nid == 1 else Q("select max(base) from providers")[0][0] + PB
    X("insert into providers(id,name,url,user,pass,max_lines,enabled,base,created) values(?,?,?,?,?,?,?,?,?)",
      nid, str(name or L("Abonnement") + f" {nid}").strip(), url, user, pw, ml, 1 if enabled else 0, base, int(time.time()))
    only_req["id"] = nid
    wake.set()
    return nid


@app.post("/api/providers/test")
def api_prov_test():
    d = request.get_json(force=True)
    if d.get("id"):
        r = prov_get(int(d["id"]))
        if not r:
            abort(404)
        prov = dict(r)
    else:
        prov = dict(url=clean_url(d.get("url")), user=(d.get("user") or "").strip(), **{"pass": d.get("pass") or ""})
    try:
        ui = api(prov).get("user_info", {})
        if not ui or str(ui.get("auth")) == "0":
            return jsonify(ok=False, error="Inloggen mislukt (gebruikersnaam of wachtwoord onjuist)")
        return jsonify(ok=True, info={k: ui.get(k) for k in ("status", "exp_date", "max_connections", "active_cons")})
    except Exception as e:  # noqa: BLE001
        return jsonify(ok=False, error=safe_err(e, prov))


@app.post("/api/providers/<int:pid>")
def api_prov_edit(pid):
    if not prov_get(pid):
        abort(404)
    d = request.get_json(force=True)
    if d.get("name"):
        X("update providers set name=? where id=?", d["name"].strip(), pid)
    if d.get("url"):
        X("update providers set url=? where id=?", clean_url(d["url"]), pid)
    if d.get("user"):
        X("update providers set user=? where id=?", d["user"].strip(), pid)
    if d.get("pass"):
        X("update providers set pass=? where id=?", d["pass"], pid)
    if "max_lines" in d:
        X("update providers set max_lines=? where id=?", max(1, min(20, inum(d["max_lines"]) or 1)), pid)
    if "enabled" in d:
        X("update providers set enabled=? where id=?", 1 if d["enabled"] else 0, pid)
    return jsonify(ok=True)


@app.delete("/api/providers/<int:pid>")
def api_prov_del(pid):
    if not prov_get(pid):
        abort(404)
    con = db()
    r = prov_get(pid)
    con.execute("delete from items where provider_id=?", (pid,))
    con.execute("delete from cats where cast(cat_id as integer)>=? and cast(cat_id as integer)<?", (r["base"], r["base"] + PB))
    con.execute("delete from providers where id=?", (pid,))
    con.commit()
    con.close()
    return jsonify(ok=True)


@app.post("/api/providers/<int:pid>/refresh")
def api_prov_refresh(pid):
    if not prov_get(pid):
        abort(404)
    only_req["id"] = pid
    wake.set()
    return jsonify(ok=True)


@app.post("/api/tmdb")
def api_tmdb_set():
    d = request.get_json(force=True)
    if d.get("clear"):
        X("delete from meta where k in ('tmdb_token','tmdb_key')")
        X("delete from meta where k='tmdb_token'")
    elif d.get("token"):
        X("delete from meta where k='tmdb_key'")
        X("insert or replace into meta values('tmdb_token',?)", d["token"].strip())
    elif d.get("key"):
        X("delete from meta where k='tmdb_token'")
        X("insert or replace into meta values('tmdb_key',?)", d["key"].strip())
    else:
        abort(400)
    return jsonify(ok=True, enabled=tmdb_enabled())


@app.post("/api/tmdb/test")
def api_tmdb_test():
    try:
        tmdb("/configuration")
        return jsonify(ok=True)
    except Exception as e:  # noqa: BLE001
        return jsonify(ok=False, error=type(e).__name__)


@app.get("/api/watch")
def api_watch():
    p = cur_profile()
    out = []
    for w in Q("select * from watch where profile_id=? order by id desc", p["id"]):
        rows = watch_matches(w, limit=12)
        csql, cargs = item_query(p["id"], w["kind"], q=w["q"], year=w["year"] or None, hide_seen=True, count=True)
        total = Q(csql, *cargs)[0][0]
        out.append(dict(id=w["id"], q=w["q"], kind=w["kind"], year=w["year"], active=bool(w["active"]),
                        total=total, items=[jitem(r) for r in rows]))
    err = Q("select v from meta where k='alert_err'")
    return jsonify(watches=out, alerts=bool(wa_ready() or EXT["senders"]), phone=bool(dest_key(p)), err=err[0]["v"] if err else "")


@app.post("/api/watch")
def api_watch_new():
    p = cur_profile()
    d = request.get_json(force=True)
    q = (d.get("q") or "").strip()
    if not norm(q):
        abort(400)
    kind = d.get("kind") if d.get("kind") in ("vod", "series") else "all"
    year = re.sub(r"\D", "", d.get("year") or "")[:4]
    wid = X("insert into watch(profile_id,q,kind,year,created) values(?,?,?,?,?)",
            p["id"], q, kind, year, int(time.time())).lastrowid
    w = Q("select * from watch where id=?", wid)[0]
    now = int(time.time())
    con = db()  # wat er nu al is geeft geen alarm
    con.executemany("insert or ignore into watch_hits values(?,?,?)", [(wid, r["id"], now) for r in watch_matches(w)])
    con.commit()
    con.close()
    return jsonify(ok=True, id=wid)


@app.post("/api/watch/<int:wid>")
def api_watch_edit(wid):
    p = cur_profile()
    d = request.get_json(force=True)
    if "active" in d:
        X("update watch set active=? where id=? and profile_id=?", 1 if d["active"] else 0, wid, p["id"])
    return jsonify(ok=True)


@app.delete("/api/watch/<int:wid>")
def api_watch_del(wid):
    p = cur_profile()
    if Q("select 1 from watch where id=? and profile_id=?", wid, p["id"]):
        X("delete from watch_hits where watch_id=?", wid)
        X("delete from watch where id=?", wid)
    return jsonify(ok=True)


@app.post("/api/watch/test")
def api_watch_test():
    p = cur_profile()
    ok = send_alert(p, L("📺 Testbericht van Couchlist: het alarm werkt."))
    return jsonify(ok=ok)


@app.get("/img/<int:iid>")
def img(iid):
    f = DATA / "img" / str(iid)
    none = DATA / "img" / f"{iid}.none"
    if not f.exists():
        if none.exists() and time.time() - none.stat().st_mtime < DAY:
            abort(404)
        r = Q("select poster from items where id=?", iid)
        url = (r[0]["poster"] if r else "") or ""
        if not url.startswith(("http://", "https://")):
            abort(404)
        url = url.replace("image.tmdb.org/t/p/original", "image.tmdb.org/t/p/w342")
        try:
            resp = requests.get(url, timeout=15, headers={"User-Agent": "Mozilla/5.0"})
            if resp.status_code != 200 or len(resp.content) > 4_000_000 or not resp.content:
                raise ValueError
            f.write_bytes(resp.content)
        except Exception:  # noqa: BLE001
            none.write_bytes(b"")
            abort(404)
    head = f.read_bytes()[:12]
    mt = "image/png" if head.startswith(b"\x89PNG") else "image/webp" if head[8:12] == b"WEBP" else "image/jpeg"
    resp = send_file(f, mimetype=mt, max_age=30 * DAY)
    return resp


# ---------- Xtream-uitvoer (voor de tv-app) ----------
def auth():
    u = request.args.get("username", "")
    p = profile_by_slug(u)
    if not p or request.args.get("password") != OUT_PASS:
        return None
    return p


def dedupe(rows):
    """Zelfde titel (TMDB-id, anders genormaliseerde naam+jaar) maar één keer, bv. 4K- en HD-versie of twee abonnementen."""
    seen, out = set(), []
    for r in rows:
        key = ("t", r["kind"], r["tmdb_id"]) if r["tmdb_id"] else ("n", r["kind"], norm(tmdb_title(r["name"])), r["year"] or "")
        if key in seen:
            continue
        seen.add(key)
        out.append(r)
    return out


def virt_rows(pid, kind, n):
    for en, nm, kinds, fn in EXT["virt"]:
        if en == n and kind in kinds:
            return fn(pid, kind)
    return dedupe(virt_rows_raw(pid, kind, n))


def virt_rows_raw(pid, kind, n):
    now = int(time.time())
    kw = dict(limit=None, order="new")
    if n == 1:
        return fetch_items(pid, kind, extra="i.new_date>=? and coalesce(s.status,'') not in ('seen')",
                           extra_args=(now - 7 * DAY,), **kw)
    if n == 2:
        return fetch_items(pid, kind, status="want", **kw)
    if n == 3:
        return fetch_items(pid, kind, extra="i.rating>=7.5 and s.status is null", order="rating", limit=150)
    if n == 4:
        return fetch_items(pid, kind, extra="i.upd_date>=? and i.new_date<i.upd_date", extra_args=(now - 7 * DAY,), **kw)
    if n == 5:
        return fetch_items(pid, kind, status="bezig", **kw)
    return []


def xt_list(p, kind):
    """(categorieën, items) zoals de Xtream-API ze teruggeeft, na filters van het profiel."""
    host = request.host_url.rstrip("/")
    prof_clean = bool(p["clean"])
    real = fetch_items(p["id"], kind, limit=None, hide_seen=bool(p["hide_seen"]))
    cats_out, items = [], []
    used = {}
    entries = []  # (n, row)
    vlist = list(VIRT[kind]) + [(n, nm) for n, nm, kinds, fn in EXT["virt"] if kind in kinds]
    for n, nm in vlist:
        rows = virt_rows(p["id"], kind, n)
        if rows:
            cats_out.append({"category_id": str(VCAT + n), "category_name": L(nm), "parent_id": 0})
            entries.extend((n, r) for r in rows)
    for fn in EXT["virt_dyn"]:  # fn(pid, kind) -> [(n, naam, rijen)] voor eigen playlists
        try:
            for n, nm, rows in fn(p["id"], kind):
                if rows:
                    cats_out.append({"category_id": str(VCAT + n), "category_name": nm, "parent_id": 0})
                    entries.extend((n, r) for r in rows)
        except Exception:  # noqa: BLE001
            pass
    names = {r["cat_id"]: r["cat_name"] for r in real}
    for r in real:
        used[r["cat_id"]] = names[r["cat_id"]]
        entries.append((0, r))
    order = prof_order(p, kind)

    def ckey(kv):
        lg = lang_of(kv[1])
        i = order.index(lg) if lg in order else len(order) + (1 if lg == "OVERIG" else 0)
        return (i, lg, kv[1].lower())

    for cid, nm in sorted(used.items(), key=ckey):
        if cid.isdigit():
            cats_out.append({"category_id": cid, "category_name": nm, "parent_id": 0})
    for i, (n, r) in enumerate(entries, 1):
        if not r["ext_id"].isdigit() or (n == 0 and not (r["cat_id"] or "").isdigit()):
            continue
        sid = int(r["ext_id"]) + n * VOFF
        cat = str(VCAT + n) if n else r["cat_id"]
        nm = clean(r["name"]) if prof_clean else r["name"]
        rt = r["rating"] or 0
        icon = f"{host}/img/{r['id']}" if r["poster"] else ""
        base = {"num": i, "name": nm, "rating": str(rt), "rating_5based": round(rt / 2, 1),
                "category_id": cat, "category_ids": [int(cat)]}
        if kind == "vod":
            base.update(stream_type="movie", stream_id=sid, stream_icon=icon, added=str(r["sd"] or r["provider_added"] or 0),
                        container_extension=r["ext"] or "mkv", custom_sid="", direct_source="")
        else:
            base.update(series_id=sid, cover=icon, plot="", cast="", director="", genre="", releaseDate=r["year"] or "",
                        last_modified=str(r["sd"] or 0), backdrop_path=[], youtube_trailer="", episode_run_time="")
        items.append(base)
    return cats_out, items


def jr(obj):
    body = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    headers = {}
    if len(body) > 10_000 and "gzip" in request.headers.get("Accept-Encoding", "").lower():
        body = gzip.compress(body, compresslevel=5)
        headers["Content-Encoding"] = "gzip"
    return Response(body, mimetype="application/json", headers=headers)


@app.get("/player_api.php")
def player_api():
    p = auth()
    if not p:
        return jr({"user_info": {"auth": 0}})
    act = request.args.get("action")
    pv = provs()
    exps = [inum(json.loads(a[0]["v"]).get("exp_date")) for a in (Q("select v from meta where k=?", f"account_{x['id']}") for x in pv) if a]
    acc = {"exp_date": str(min([e for e in exps if e] or [0])) if any(exps) else ""}
    lines = sum((x["max_lines"] or 1) for x in pv) or 1
    host, _, port = request.host.partition(":")
    if not act:
        return jr({"user_info": {"username": p["slug"], "password": OUT_PASS, "message": "", "auth": 1,
                                 "status": "Active", "exp_date": acc.get("exp_date") or "", "is_trial": "0",
                                 "active_cons": "0", "created_at": "0", "max_connections": str(lines),
                                 "allowed_output_formats": ["m3u8", "ts"]},
                   "server_info": {"url": host, "port": port or "80", "https_port": "443", "server_protocol": "http",
                                   "rtmp_port": "0", "timezone": "Europe/Amsterdam",
                                   "timestamp_now": int(time.time()),
                                   "time_now": time.strftime("%Y-%m-%d %H:%M:%S")}})
    for fn in EXT["xtream"]:  # fn(profiel, actie, args) -> JSON-waarde of None
        res = fn(p, act, request.args)
        if res is not None:
            return jr(res)
    if act in ("get_live_categories", "get_live_streams"):
        return jr([])
    kind = "vod" if act.startswith("get_vod") else "series" if act.startswith("get_series") else None
    if kind not in KINDS:
        return jr([])
    if act in ("get_vod_categories", "get_series_categories"):
        return jr(xt_list(p, kind)[0])
    if act in ("get_vod_streams", "get_series"):
        cats, items = xt_list(p, kind)
        cid = request.args.get("category_id")
        return jr([x for x in items if x["category_id"] == cid] if cid else items)
    if act in ("get_vod_info", "get_series_info"):
        raw = request.args.get("vod_id" if kind == "vod" else "series_id", "0")
        ext = split_sid(raw)[0] if raw.isdigit() else raw
        rows = Q("select * from items where kind=? and ext_id=?", kind, ext)
        if not rows:
            return jr({})
        r = rows[0]
        d = ensure_details(r)
        if kind == "series":
            base = (prov_get(r["provider_id"] or 1) or {"base": 0})["base"]
            if base:
                d = json.loads(json.dumps(d))
                eps = d.get("episodes") or {}
                for lst in (eps.values() if isinstance(eps, dict) else [eps]):
                    for e in (lst if isinstance(lst, list) else [lst]):
                        if isinstance(e, dict) and e.get("id") is not None:
                            e["id"] = nsid(base, e["id"])
            return jr(d)
        info = d.get("info") or {}
        info.setdefault("movie_image", f"{request.host_url.rstrip('/')}/img/{r['id']}" if r["poster"] else "")
        return jr({"info": info, "movie_data": {"stream_id": int(raw), "name": r["name"], "added": str(r["new_date"]),
                                                "category_id": r["cat_id"], "container_extension": r["ext"] or "mkv"}})
    return jr([])


@app.after_request
def log_tv(resp):
    """Verzoeken van de tv-app loggen (zonder wachtwoord), zodat een foutmelding op tv terug te vinden is."""
    path = request.path
    if path == "/player_api.php" or path.startswith(("/movie/", "/series/")):
        if path == "/player_api.php":
            what = " ".join(f"{k}={v}" for k, v in request.args.items() if k not in ("username", "password"))
        else:
            parts = path.split("/")
            what = f"{parts[1]} {parts[-1]}"
        logging.getLogger("tv").warning("%s %s %s", request.args.get("username") or "", what, resp.status_code)
    return resp


def play(seg, u, f):
    p = profile_by_slug(u)
    pw = request.view_args.get("pw")
    if not p or pw != OUT_PASS:
        abort(401)
    sid, _, ext = f.rpartition(".")
    if not sid.isdigit():
        abort(404)
    ext_id, raw = split_sid(sid)
    prov = prov_by_base(int(ext_id) // PB * PB)
    if not prov:
        abort(404)
    kind = "vod" if seg == "movie" else "ep"
    now = int(time.time())
    if not Q("select 1 from plays where profile_id=? and kind=? and ext_id=? and ts>?", p["id"], kind, ext_id, now - 300):
        X("insert into plays(profile_id,kind,ext_id,ts) values(?,?,?,?)", p["id"], kind, ext_id, now)
        cur = Q("select status from state where profile_id=? and kind=? and ext_id=?", p["id"], kind, ext_id)
        # Niet meer direct 'gezien': features/finish.py markeert dat pas als je (bijna) tot het einde keek.
        if kind == "vod" and (not cur or cur[0]["status"] not in ("ignore", "seen")):
            X("insert or replace into state values(?,?,?,?,?)", p["id"], kind, ext_id, "bezig", now)
        _hooks("played", p, kind, ext_id)
        if kind == "ep":
            e = Q("select series_ext from eps where ep_id=?", ext_id)
            if e:
                cur = Q("select status from state where profile_id=? and kind='series' and ext_id=?", p["id"], e[0][0])
                if not cur or cur[0]["status"] in ("want",):
                    X("insert or replace into state values(?,?,?,?,?)", p["id"], "series", e[0][0], "bezig", now)
    return redirect(f"{prov['url'].rstrip('/')}/{seg}/{prov['user']}/{prov['pass']}/{raw}.{ext or 'mkv'}", 302)


@app.get("/movie/<u>/<pw>/<f>")
def r_movie(u, pw, f):
    return play("movie", u, f)


@app.get("/series/<u>/<pw>/<f>")
def r_series(u, pw, f):
    return play("series", u, f)


@app.get("/api/connect")
def api_connect():
    return jsonify(host=request.host, user=cur_profile()["slug"], password=OUT_PASS)


init_db()
load_ext()
if os.environ.get("NO_SYNC") != "1":
    threading.Thread(target=loop, daemon=True).start()
    threading.Thread(target=enrich_loop, daemon=True).start()

if __name__ == "__main__":
    from waitress import serve
    serve(app, host="0.0.0.0", port=int(os.environ.get("PORT", "8080")), threads=32)
