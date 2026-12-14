"""Live-tv: kanalen per abonnement (opt-in), gids (EPG), Filmavond-zender (experimenteel) en nachtelijke
gezondheidscontrole van favoriete kanalen (opt-in).

Id-schema voor live (los van films/series, want tv-spelers bewaren stream-id's als 32-bits int < 2^31):
  slot          = abonnement.base // core.PB      (eerste abonnement 0, tweede 1, ...; max. slot 19)
  kanaal-id     = slot * LB + ruw provider-id     (LB = 100_000_000; ruw id moet < FAVOFF = 50_000_000 zijn)
  favoriet      = kanaal-id + FAVOFF              (kopie in de categorie "★ Favorieten")
  categorie-id  = slot * LB + ruw categorie-id    ("Zonder categorie" = slot * LB + FAVOFF - 1)
  Filmavond     = FA_BASE + profiel-id            (FA_BASE = 2_100_000_000)
  speciale categorieën: FAV_CAT = 2_100_000_001, FA_CAT = 2_100_000_000
Hoogste gewone kanaal-id: 19 * LB + 99_999_999 = 1_999_999_999 (< 2_147_483_647).
Kanalen met een ruw id >= FAVOFF of abonnementen met slot > 19 worden overgeslagen (en geteld).

Verbindingsregels: kanaallijsten en EPG alleen ophalen als er volgens user_info een lijn vrij is; streams worden nooit
doorgegeven (alleen 302). De gezondheidscontrole loopt alleen 03:00-06:00, alleen als niemand kijkt, alleen voor
favoriete kanalen, max. N per nacht, met HEAD (of korte GET) van max. 2 s en Connection: close.
"""
from lang import L
import base64
import calendar
import datetime as dt
import gzip
import json
import re
import threading
import time
import xml.etree.ElementTree as ET
from urllib.parse import quote
from xml.sax.saxutils import escape as xesc, quoteattr

import requests
from flask import Response, abort, jsonify, redirect, request

LB = 100_000_000
FAVOFF = 50_000_000
NOCAT = FAVOFF - 1
MAXSLOT = 19
FA_BASE = 2_100_000_000
FA_CAT = 2_100_000_000
FAV_CAT = 2_100_000_001
DAY = 86400
MAX_EPG_BYTES = 1_500_000_000
UA = {"User-Agent": "Mozilla/5.0", "Connection": "close"}
WD = ["ma", "di", "wo", "do", "vr", "za", "zo"]

SCHEMA = """
create table if not exists livetv_cat(id integer primary key, provider_id integer, raw_id text, name text, lang text,
 seen_run integer, removed_at integer);
create table if not exists livetv_ch(id integer primary key, provider_id integer, raw_id integer, name text, cname text,
 nkey text, cat_id integer, icon text, epg_id text, num integer, seen_run integer, removed_at integer,
 fails integer default 0, dead_at integer, checked_at integer default 0);
create index if not exists livetv_ch_p on livetv_ch(provider_id, removed_at);
create table if not exists livetv_hidden(profile_id integer, kind text, ref integer, primary key(profile_id, kind, ref));
create table if not exists livetv_fav(profile_id integer, ch_id integer, ts integer, primary key(profile_id, ch_id));
create table if not exists livetv_epg(ch_id integer, start integer, stop integer, title text, descr text, src text);
create index if not exists livetv_epg_i on livetv_epg(ch_id, stop);
-- eigen namen per profiel voor kanalen (kind ch) en lijsten (kind cat); de naam van de provider blijft bewaard
create table if not exists livetv_name(profile_id integer, kind text, ref integer, name text, primary key(profile_id, kind, ref));
create table if not exists livetv_plays(id integer primary key, profile_id integer, ch_id integer, ts integer);
"""

C = None  # core (app-module), gezet in register()

# ---------- namen ----------
SUPS = re.compile(r"[ʰ-˿ᴬ-ᵪᶛ-ᶿ⁰-₟]+")  # ᴴᴰ ᶠᴴᴰ ⁴ᴷ e.d.
PRE2 = re.compile(r"^\s*(?:[A-Z]{2,3}\s*(?::|\s-|-\s)\s*)+")                  # "NL: ", "NL - "
SEP = re.compile(r"^\s*[#=*~_\-–—|]{2,}.*[#=*~_\-–—|]{2,}\s*$")                # "##### NL #####"
QUAL = {"hd", "fhd", "uhd", "sd", "4k", "8k", "hevc", "h265", "h264", "hdr", "1080p", "1080", "720p", "720",
        "50fps", "60fps", "backup", "raw", "multi", "vip"}


def cname(n):
    x = C.clean(n or "")
    x = PRE2.sub("", x)
    x = SUPS.sub("", x)
    x = re.sub(r"\s+", " ", x).strip(" -|:")
    return x or (n or "").strip()


def nkey(n, xid=False):
    """Sleutel om EPG-kanalen op naam te koppelen: 'NL| NPO 1 FHD' en 'NPO1.nl' -> 'npo1'."""
    n = n or ""
    if xid:
        n = re.sub(r"\.[A-Za-z]{2,3}$", "", n.strip())
    return "".join(t for t in C.norm(cname(n)).split() if t not in QUAL)


def b64(s):
    return base64.b64encode((s or "").encode("utf-8")).decode()


def loc(t):
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t))


# ---------- instellingen ----------
def master_on():
    """Hoofdschakelaar live-tv; zonder keuze aan (de schakelaar per abonnement staat standaard uit)."""
    return C.cfg_get("livetv_master") != "0"


def health_master():
    """Hoofdschakelaar gezondheidscontrole; zonder keuze alleen aan als hij al bij een abonnement aan stond."""
    v = C.cfg_get("livetv_health_all")
    if v in ("0", "1"):
        return v == "1"
    return any(C.cfg_get(f"livetv_health_{pv['id']}") == "1" for pv in C.provs())


def live_on(pid):
    return master_on() and C.cfg_get(f"livetv_on_{pid}") == "1"


def health_on(pid):
    return C.cfg_get(f"livetv_health_{pid}") == "1"


def slot_of(prov):
    b = prov["base"] or 0
    s, r = divmod(b, C.PB)
    return s if r == 0 and 0 <= s <= MAXSLOT else None


def rng(prov):
    s = slot_of(prov)
    return (s * LB, s * LB + FAVOFF) if s is not None else (None, None)


def base_id(sid):
    """Stream-id uit de tv-app (ook favoriet-kopie) -> kanaal-id."""
    slot, rest = divmod(int(sid), LB)
    return slot * LB + rest % FAVOFF


def acc_ui(prov):
    r = C.Q("select v from meta where k=?", f"account_{prov['id']}")
    try:
        return json.loads(r[0]["v"]) if r else {}
    except (ValueError, TypeError):
        return {}


def line_free_cached(prov):
    ui = acc_ui(prov)
    limit = prov["max_lines"] or C.inum(ui.get("max_connections")) or 1
    return C.inum(ui.get("active_cons")) < limit


def fresh_ui(prov):
    ui = C.api(prov).get("user_info", {}) or {}
    C.X("insert or replace into meta values(?,?)", f"account_{prov['id']}", json.dumps(ui))
    return ui


def set_info(key, pid, **kw):
    C.cfg_set(f"livetv_{key}_{pid}", json.dumps(dict(kw, ts=int(time.time())), ensure_ascii=False))


def get_info(key, pid):
    try:
        return json.loads(C.cfg_get(f"livetv_{key}_{pid}", "") or "{}")
    except ValueError:
        return {}


# ---------- kanalen ophalen ----------
def sync_live(prov):
    pid = prov["id"]
    slot = slot_of(prov)
    if slot is None:
        set_info("sync", pid, ok=False, error="abonnement valt buiten het live-id-schema (max. 20 abonnementen)")
        return
    now = int(time.time())
    try:
        cats = C.api(prov, "get_live_categories")
        lst = C.api(prov, "get_live_streams")
        if not isinstance(lst, list) or not isinstance(cats, list):
            raise RuntimeError("onverwacht antwoord van provider")
        prev = C.Q("select count(*) from livetv_ch where provider_id=? and removed_at is null", pid)[0][0]
        if not lst or (prev >= 100 and len(lst) < prev * 0.5):
            raise RuntimeError(f"verdacht antwoord ({len(lst)} kanalen tegen {prev} eerder); niets gewijzigd")
        cmap, catrows = {}, []
        for x in cats:
            raw = str(x.get("category_id") or "")
            if not raw.isdigit() or int(raw) >= NOCAT:
                continue
            nm = (x.get("category_name") or "?").strip()
            cmap[raw] = slot * LB + int(raw)
            catrows.append((cmap[raw], pid, raw, nm, C.lang_of(nm), now))
        chrows, skipped, nocat = [], 0, False
        for x in lst:
            try:
                raw = int(x.get("stream_id"))
            except (TypeError, ValueError):
                continue
            if raw < 0 or raw >= FAVOFF:
                skipped += 1
                continue
            nm = (x.get("name") or "").strip()
            if not nm or SEP.match(nm):
                continue
            cid = cmap.get(str(x.get("category_id") or ""))
            if cid is None:
                cid, nocat = slot * LB + NOCAT, True
            chrows.append((slot * LB + raw, pid, raw, nm, cname(nm), nkey(nm), cid, x.get("stream_icon") or "",
                           str(x.get("epg_channel_id") or "").strip(), C.inum(x.get("num")), now))
        if nocat:
            catrows.append((slot * LB + NOCAT, pid, "", "Zonder categorie", "OVERIG", now))
        con = C.db()
        try:
            con.executemany("insert into livetv_cat(id,provider_id,raw_id,name,lang,seen_run,removed_at) values(?,?,?,?,?,?,null) "
                            "on conflict(id) do update set provider_id=excluded.provider_id,name=excluded.name,lang=excluded.lang,"
                            "seen_run=excluded.seen_run,removed_at=null", catrows)
            con.execute("update livetv_cat set removed_at=? where provider_id=? and removed_at is null and seen_run<>?", (now, pid, now))
            con.executemany("insert into livetv_ch(id,provider_id,raw_id,name,cname,nkey,cat_id,icon,epg_id,num,seen_run) "
                            "values(?,?,?,?,?,?,?,?,?,?,?) on conflict(id) do update set provider_id=excluded.provider_id,"
                            "name=excluded.name,cname=excluded.cname,nkey=excluded.nkey,cat_id=excluded.cat_id,icon=excluded.icon,"
                            "epg_id=excluded.epg_id,num=excluded.num,seen_run=excluded.seen_run,removed_at=null", chrows)
            removed = con.execute("update livetv_ch set removed_at=? where provider_id=? and removed_at is null and seen_run<>?",
                                  (now, pid, now)).rowcount
            con.commit()
        finally:
            con.close()
        set_info("sync", pid, ok=True, channels=len(chrows), cats=len(catrows), skipped=skipped, removed=removed)
    except Exception as e:  # noqa: BLE001
        set_info("sync", pid, ok=False, error=C.safe_err(e, prov))


# ---------- EPG ----------
def xt(s):
    m = re.match(r"\s*(\d{14})\s*([+-]\d{4})?", s or "")
    if not m:
        return None
    d = m.group(1)
    try:
        t = calendar.timegm((int(d[:4]), int(d[4:6]), int(d[6:8]), int(d[8:10]), int(d[10:12]), int(d[12:14]), 0, 0, 0))
    except (ValueError, OverflowError):
        return None
    tz = m.group(2)
    if tz:
        t -= (int(tz[1:3]) * 3600 + int(tz[3:5]) * 60) * (1 if tz[0] == "+" else -1)
    return t


class Src:
    """Leest een HTTP-stroom met een maximale omvang; de eerste bytes zijn al gelezen (gzip-herkenning)."""

    def __init__(self, head, raw):
        self.head, self.raw, self.n = head, raw, 0

    def read(self, n=65536):
        if n is None or n < 0:
            n = 65536
        if self.head:
            b, self.head = self.head, b""
            return b + (self.raw.read(n - len(b)) if n > len(b) else b"")
        b = self.raw.read(n)
        self.n += len(b)
        if self.n > MAX_EPG_BYTES:
            raise RuntimeError("EPG-bestand te groot")
        return b


def parse_xmltv(stream, chans, only, lo, hi, emit):
    """chans: [(kanaal-id, epg_id, nkey)]. Koppelt eerst op epg_channel_id, anders op genormaliseerde naam."""
    by_epg, by_key = {}, {}
    for cid, eid, key in chans:
        if eid:
            by_epg.setdefault(eid.lower(), []).append(cid)
        if key:
            by_key.setdefault(key, []).append(cid)
    cmap, owner, fixed = {}, {}, set()  # xmltv-id -> kanalen; kanaal -> xmltv-id (op naam); kanalen met exacte koppeling
    n, root = 0, None
    for ev, el in ET.iterparse(stream, events=("start", "end")):
        if ev == "start":
            if root is None:
                root = el
            continue
        tag = el.tag
        if tag == "channel":
            xid = el.get("id") or ""
            exact = set(by_epg.get(xid.lower(), ()))
            for c in exact:  # exacte koppeling wint van een eerdere naamkoppeling
                if c in owner:
                    cmap.get(owner.pop(c), set()).discard(c)
            fixed |= exact
            tgt = set(exact)
            keys = {nkey(dn.text or "") for dn in el.findall("display-name")} | {nkey(xid, xid=True)}
            for k in keys:
                for c in (by_key.get(k, ()) if k else ()):
                    if c not in owner and c not in fixed and c not in tgt:
                        owner[c] = xid
                        tgt.add(c)
            if tgt:
                cmap.setdefault(xid, set()).update(tgt)
            root.clear()
        elif tag == "programme":
            xid = el.get("channel") or ""
            tgt = cmap.get(xid)
            if tgt is None:
                tgt = cmap[xid] = set(by_epg.get(xid.lower(), ()))
            if tgt:
                s, e = xt(el.get("start")), xt(el.get("stop"))
                if s and not e:
                    e = s + 3600
                if s and e > s and e > lo and s < hi:
                    title = (el.findtext("title") or "").strip()[:200]
                    desc = (el.findtext("desc") or "").strip()[:800]
                    for c in tgt:
                        if only is None or c in only:
                            emit((c, s, e, title, desc))
                            n += 1
            root.clear()
    return n


def load_epg(url, chans, only, lo, hi, tag, lo_id, hi_id):
    r = requests.get(url, stream=True, timeout=(10, 120), headers=UA)
    con = C.db()
    new = tag + "_new"
    try:
        r.raise_for_status()
        r.raw.decode_content = True
        head = r.raw.read(2)
        src = Src(head, r.raw)
        if head == b"\x1f\x8b":
            src = gzip.GzipFile(fileobj=src)
        con.execute("delete from livetv_epg where src=? and ch_id>=? and ch_id<?", (new, lo_id, hi_id))
        con.commit()
        buf = []
        ins = "insert into livetv_epg(ch_id,start,stop,title,descr,src) values(?,?,?,?,?,?)"

        def emit(row):
            buf.append(row + (new,))
            if len(buf) >= 5000:
                con.executemany(ins, buf)
                con.commit()  # korte transacties: de rest van de app blijft kunnen schrijven
                buf.clear()

        n = parse_xmltv(src, chans, only, lo, hi, emit)
        if buf:
            con.executemany(ins, buf)
        if n:
            con.execute("delete from livetv_epg where src=? and ch_id>=? and ch_id<?", (tag, lo_id, hi_id))
            con.execute("update livetv_epg set src=? where src=? and ch_id>=? and ch_id<?", (tag, new, lo_id, hi_id))
        con.commit()
        return n
    finally:
        try:
            con.rollback()
            con.execute("delete from livetv_epg where src=? and ch_id>=? and ch_id<?", (new, lo_id, hi_id))
            con.commit()
        except Exception:  # noqa: BLE001
            pass
        con.close()
        r.close()


def refresh_epg(prov):
    pid = prov["id"]
    lo_id, hi_id = rng(prov)
    if lo_id is None:
        return
    now = int(time.time())
    lo, hi = now - DAY, now + 3 * DAY
    chans = [(r["id"], r["epg_id"], r["nkey"]) for r in
             C.Q("select id,epg_id,nkey from livetv_ch where provider_id=? and removed_at is null", pid)]
    C.cfg_set(f"livetv_epgday_{pid}", time.strftime("%Y-%m-%d"))
    if not chans:
        return
    info = {}
    url = f"{prov['url'].rstrip('/')}/xmltv.php?username={quote(prov['user'])}&password={quote(prov['pass'])}"
    try:
        info["provider"] = load_epg(url, chans, None, lo, hi, "p", lo_id, hi_id)
    except Exception as e:  # noqa: BLE001
        info["provider_error"] = C.safe_err(e, prov)
    ext = C.cfg_get(f"livetv_epgurl_{pid}", "")
    if ext:
        have = {r[0] for r in C.Q("select distinct ch_id from livetv_epg where ch_id>=? and ch_id<? and src='p' and stop>?",
                                  lo_id, hi_id, now)}
        only = {c[0] for c in chans} - have
        try:
            info["extern"] = load_epg(ext, chans, only, lo, hi, "x", lo_id, hi_id) if only else 0
        except Exception as e:  # noqa: BLE001  (geen URL in de melding: die kan een sleutel bevatten)
            code = getattr(getattr(e, "response", None), "status_code", None)
            info["extern_error"] = type(e).__name__ + (f" (HTTP {code})" if code else "")
    info["mapped"] = C.Q("select count(distinct ch_id) from livetv_epg where ch_id>=? and ch_id<? and src in ('p','x')",
                         lo_id, hi_id)[0][0]
    set_info("epg", pid, **info)


def prune():
    now = int(time.time())
    C.X("delete from livetv_epg where stop<?", now - DAY)
    C.X("delete from livetv_plays where ts<?", now - 30 * DAY)
    alive = [p["id"] for p in C.provs(False)]
    if alive:
        qs = ",".join("?" * len(alive))
        C.X(f"delete from livetv_ch where provider_id not in ({qs})", *alive)
        C.X(f"delete from livetv_cat where provider_id not in ({qs})", *alive)
        C.X("delete from livetv_epg where ch_id not in (select id from livetv_ch)")


def run_provider(prov, epg_force=False):
    sync_live(prov)
    if epg_force or C.cfg_get(f"livetv_epgday_{prov['id']}") != time.strftime("%Y-%m-%d"):
        refresh_epg(prov)


def after_sync():
    """Na elke ophaalronde van de kern (die houdt sync_lock al vast)."""
    for prov in C.provs():
        if not live_on(prov["id"]):
            continue
        if not line_free_cached(prov):  # kern heeft dit abonnement uitgesteld: lijn in gebruik
            continue
        try:
            run_provider(prov)
        except Exception as e:  # noqa: BLE001
            set_info("sync", prov["id"], ok=False, error=C.safe_err(e, prov))
    try:
        prune()
    except Exception:  # noqa: BLE001
        pass


manual = {"busy": False}


def manual_refresh(pid):
    if not C.sync_lock.acquire(blocking=False):
        return
    manual["busy"] = True
    try:
        for prov in C.provs():
            if (pid and prov["id"] != pid) or not live_on(prov["id"]):
                continue
            try:
                ui = fresh_ui(prov)
                limit = prov["max_lines"] or C.inum(ui.get("max_connections")) or 1
                if C.inum(ui.get("active_cons")) >= limit:
                    set_info("sync", prov["id"], ok=False, error="uitgesteld: alle lijnen in gebruik")
                    continue
                run_provider(prov, epg_force=True)
            except Exception as e:  # noqa: BLE001
                set_info("sync", prov["id"], ok=False, error=C.safe_err(e, prov))
        prune()
    finally:
        manual["busy"] = False
        C.sync_lock.release()


# ---------- profielweergave ----------
def lang_rank(p):
    order = C.prof_order(p)

    def key(lang, name):
        lg = (lang or "OVERIG").upper()
        i = order.index(lg) if lg in order else len(order) + (1 if lg == "OVERIG" else 0)
        return (i, lg, (name or "").lower())
    return key


def chan_rows(p):
    pids = [x["id"] for x in C.provs() if live_on(x["id"]) and slot_of(x) is not None]
    if not pids:
        return []
    qs = ",".join("?" * len(pids))
    return C.Q(f"""select c.id, c.provider_id, c.raw_id, c.name, coalesce(nc.name,c.cname) cname, c.cname ocname,
        c.cat_id, c.icon, c.num, c.dead_at, c.fails,
        coalesce(nk.name,k.name,'?') catname, coalesce(k.name,'?') ocatname, coalesce(k.lang,'OVERIG') lang,
        exists(select 1 from livetv_hidden h where h.profile_id=? and h.kind='cat' and h.ref=c.cat_id) hcat,
        exists(select 1 from livetv_hidden h where h.profile_id=? and h.kind='ch' and h.ref=c.id) hch,
        exists(select 1 from livetv_fav f where f.profile_id=? and f.ch_id=c.id) fav
        from livetv_ch c left join livetv_cat k on k.id=c.cat_id
        left join livetv_name nc on nc.profile_id=? and nc.kind='ch' and nc.ref=c.id
        left join livetv_name nk on nk.profile_id=? and nk.kind='cat' and nk.ref=c.cat_id
        where c.removed_at is null and c.provider_id in ({qs})""", p["id"], p["id"], p["id"], p["id"], p["id"], *pids)


def sorted_rows(p, rows):
    key = lang_rank(p)
    return sorted(rows, key=lambda r: key(r["lang"], r["catname"]) + (r["num"] or 10**9, (r["cname"] or "").lower()))


def visible(p):
    return sorted_rows(p, [r for r in chan_rows(p) if not r["hcat"] and not r["hch"]])


# ---------- Filmavond (experimenteel) ----------
def fa_cfg(pid):
    try:
        d = json.loads(C.cfg_get(f"livetv_fa_{pid}", "") or "{}")
    except ValueError:
        d = {}
    days = [int(x) for x in d.get("days", [4, 5]) if str(x).isdigit() and 0 <= int(x) <= 6]
    tm = d.get("time") if re.match(r"^\d{1,2}:\d{2}$", str(d.get("time") or "")) else "20:30"
    return dict(on=bool(d.get("on")), days=days, time=tm, per=max(1, min(3, C.inum(d.get("per")) or 1)))


def film_dur(r):
    try:
        info = (json.loads(r["details"]) if r["details"] else {}).get("info") or {}
    except (ValueError, TypeError, AttributeError):
        info = {}
    sec = C.inum(info.get("duration_secs"))
    if not sec:
        m = re.match(r"^\s*(\d+):(\d{2})(?::(\d{2}))?", str(info.get("duration") or ""))
        if m:
            sec = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3) or 0)
        else:
            m = re.search(r"(\d+)\s*min", str(info.get("duration") or ""))
            sec = int(m.group(1)) * 60 if m else 0
    sec = max(30 * 60, min(5 * 3600, sec or 2 * 3600))
    return (sec + 10 * 60 + 299) // 300 * 300  # 10 min pauze, afgerond op 5 minuten


def fa_films(pid):
    rows = C.fetch_items(pid, "vod", status="want", limit=None, order="name")
    try:
        rows = C.dedupe(rows)
    except Exception:  # noqa: BLE001
        pass
    rows = sorted(rows, key=lambda r: r["id"])
    return [dict(id=r["id"], ext_id=r["ext_id"], name=r["name"], year=r["year"], provider_id=r["provider_id"],
                 ext=r["ext"], dur=film_dur(r)) for r in rows if r["ext_id"].isdigit()]


def fa_schedule(pid, lo, hi):
    cfg = fa_cfg(pid)
    if not cfg["on"] or not cfg["days"]:
        return []
    films = fa_films(pid)
    if not films:
        return []
    hh, mm = (int(x) for x in cfg["time"].split(":"))
    per = min(cfg["per"], len(films))
    out = []
    d = dt.date.fromtimestamp(lo) - dt.timedelta(days=1)
    end = dt.date.fromtimestamp(hi)
    while d <= end:
        if d.weekday() in cfg["days"]:
            t = int(dt.datetime(d.year, d.month, d.day, min(hh, 23), min(mm, 59)).timestamp())
            for k in range(per):
                f = films[(d.toordinal() * per + k) % len(films)]
                out.append((t, t + f["dur"], f))
                t += f["dur"]
        d += dt.timedelta(days=1)
    return [x for x in out if x[1] > lo and x[0] < hi]


def fa_title(f):
    y = f" ({f['year']})" if f.get("year") and f["year"] not in f["name"] else ""
    return f"🎬 {C.clean(f['name'])}{y} · " + L("start vanaf begin")


def fa_progs(pid, lo, hi):
    sl = fa_schedule(pid, lo, hi + 8 * DAY)
    if not sl:
        return []
    out, cur = [], lo
    for i, (s, e, f) in enumerate(sl):
        if s >= hi:
            break
        if s > cur:
            out.append((cur, s, L("Filmavond · straks: {} ({} {})", C.clean(f['name']), L(WD[time.localtime(s).tm_wday]),
                                 time.strftime('%H:%M', time.localtime(s))), L("Nog geen film. Zet deze zender aan als de film begint.")))
        if e > lo:
            out.append((s, e, fa_title(f),
                        L("Uit je lijst (★ Mijn lijst). Experimenteel: de film start altijd vanaf het begin, ook als je later inschakelt.")))
        cur = max(cur, e)
    if cur < hi:
        nxt = next((x for x in sl if x[0] >= cur), None)
        out.append((cur, hi, L("Filmavond · straks: {}", C.clean(nxt[2]["name"])) if nxt else L("Filmavond · niets gepland"), ""))
    return out


def fa_now(pid, now=None):
    now = now or int(time.time())
    sl = fa_schedule(pid, now - DAY, now + 8 * DAY)
    for s, e, f in sl:
        if s <= now < e:
            return f, s, e
    nxt = [x for x in sl if x[0] > now]
    return (nxt[0][2], nxt[0][0], nxt[0][1]) if nxt else (None, 0, 0)


def fa_visible(p):
    cfg = fa_cfg(p["id"])
    return cfg["on"] and cfg["days"] and bool(fa_films(p["id"]))


# ---------- programmagegevens ----------
def progs(p, sid, lo, hi, limit=None):
    sid = int(sid)
    if sid >= FA_BASE:
        rows = [x for x in fa_progs(p["id"], lo, hi) if x[1] > lo]
    else:
        rows, seen = [], set()
        for r in C.Q("select start,stop,title,descr from livetv_epg where ch_id=? and stop>? and start<? and src in ('p','x') "
                     "order by start", base_id(sid), lo, hi):
            if r[0] not in seen:
                seen.add(r[0])
                rows.append(tuple(r))
    return rows[:limit] if limit else rows


def now_next(ids, now):
    out = {}
    if not ids:
        return out
    for i in range(0, len(ids), 400):
        part = ids[i:i + 400]
        for r in C.Q(f"select ch_id,start,stop,title from livetv_epg where ch_id in ({','.join('?' * len(part))}) "
                     f"and stop>? and start<? and src in ('p','x') order by ch_id,start", *part, now, now + 12 * 3600):
            lst = out.setdefault(r["ch_id"], [])
            if len(lst) < 2 and (not lst or lst[-1]["start"] != r["start"]):
                lst.append(dict(start=r["start"], stop=r["stop"], title=r["title"]))
    return out


# ---------- Xtream-uitvoer ----------
def xt_live(p):
    rows = visible(p)
    favs = [r for r in rows if r["fav"]]
    cats, seen = [], set()
    if favs:
        cats.append({"category_id": str(FAV_CAT), "category_name": L("★ Favorieten"), "parent_id": 0})
    fa = fa_visible(p)
    if fa:
        cats.append({"category_id": str(FA_CAT), "category_name": L("🎬 Filmavond (experimenteel)"), "parent_id": 0})
    for r in rows:
        if r["cat_id"] not in seen:
            seen.add(r["cat_id"])
            cats.append({"category_id": str(r["cat_id"]), "category_name": r["catname"], "parent_id": 0})
    items = []

    def add(sid, name, icon, epg, cat):
        items.append({"num": len(items) + 1, "name": name, "stream_type": "live", "stream_id": sid, "stream_icon": icon or "",
                      "epg_channel_id": epg, "added": "0", "is_adult": 0, "category_id": str(cat), "category_ids": [cat],
                      "custom_sid": "", "tv_archive": 0, "direct_source": "", "tv_archive_duration": 0})
    for r in favs:
        add(r["id"] + FAVOFF, r["cname"], r["icon"], f"lt{r['id']}", FAV_CAT)
    if fa:
        add(FA_BASE + p["id"], L("🎬 Filmavond"), "", f"lt{FA_BASE + p['id']}", FA_CAT)
    for r in rows:
        add(r["id"], r["cname"], r["icon"], f"lt{r['id']}", r["cat_id"])
    return cats, items


def epg_entry(sid, s, e, title, desc, now):
    return {"id": str(s), "epg_id": "", "title": b64(title), "lang": "", "start": loc(s), "end": loc(e),
            "description": b64(desc), "channel_id": f"lt{base_id(sid) if sid < FA_BASE else sid}",
            "start_timestamp": str(s), "stop_timestamp": str(e), "now_playing": 1 if s <= now < e else 0, "has_archive": 0}


def xtream_hook(p, act, args):
    try:
        if act == "get_live_categories":
            return xt_live(p)[0]
        if act == "get_live_streams":
            items = xt_live(p)[1]
            cid = args.get("category_id")
            return [x for x in items if x["category_id"] == cid] if cid else items
        if act in ("get_short_epg", "get_simple_data_table"):
            sid = args.get("stream_id", "")
            if not sid.isdigit():
                return {"epg_listings": []}
            now = int(time.time())
            if act == "get_short_epg":
                rows = progs(p, sid, now, now + 3 * DAY, limit=max(1, min(50, C.inum(args.get("limit")) or 4)))
            else:
                rows = progs(p, sid, now - DAY, now + 3 * DAY)
            return {"epg_listings": [epg_entry(int(sid), *r, now) for r in rows]}
    except Exception as e:  # noqa: BLE001  (een fout hier mag de tv-app niet breken)
        print(f"[livetv] {act}: {type(e).__name__}: {e}", flush=True)
        if act in ("get_short_epg", "get_simple_data_table"):
            return {"epg_listings": []}
        return []
    return None


def xmltv_out():
    p = C.auth()
    if not p:
        abort(401)
    now = int(time.time())
    lo, hi = now - DAY, now + 3 * DAY
    rows = visible(p)
    fa = fa_visible(p)
    pid = p["id"]
    fa_list = fa_progs(pid, lo, hi) if fa else []  # nog binnen het verzoek berekenen (filters kunnen request gebruiken)

    def gen():
        yield '<?xml version="1.0" encoding="UTF-8"?>\n<tv generator-info-name="couchlist">\n'
        if fa:
            yield f'<channel id="lt{FA_BASE + pid}"><display-name>{xesc(L("🎬 Filmavond"))}</display-name></channel>\n'
        for r in rows:
            ic = f"<icon src={quoteattr(r['icon'])}/>" if r["icon"] else ""
            yield f"<channel id=\"lt{r['id']}\"><display-name>{xesc(r['cname'])}</display-name>{ic}</channel>\n"
        fmt = lambda t: time.strftime("%Y%m%d%H%M%S +0000", time.gmtime(t))  # noqa: E731

        def prog(cid, s, e, title, desc):
            d = f"<desc>{xesc(desc)}</desc>" if desc else ""
            return f'<programme start="{fmt(s)}" stop="{fmt(e)}" channel="lt{cid}"><title>{xesc(title or "")}</title>{d}</programme>\n'
        for s, e, t, d in fa_list:
            yield prog(FA_BASE + pid, s, e, t, d)
        ids = [r["id"] for r in rows]
        for i in range(0, len(ids), 400):
            part = ids[i:i + 400]
            last = (None, None)
            for r in C.Q(f"select ch_id,start,stop,title,descr from livetv_epg where ch_id in ({','.join('?' * len(part))}) "
                         f"and stop>? and start<? and src in ('p','x') order by ch_id,start", *part, lo, hi):
                if (r[0], r[1]) == last:
                    continue
                last = (r[0], r[1])
                yield prog(*r)
        yield "</tv>\n"
    if "gzip" in request.headers.get("Accept-Encoding", "").lower():
        import zlib

        def gz():  # 60+ MB XML wordt ~10x kleiner; belangrijk voor telefoons op wifi
            z = zlib.compressobj(6, zlib.DEFLATED, 31)
            buf = []
            for chunk in gen():
                buf.append(chunk)
                if len(buf) >= 400:
                    out = z.compress("".join(buf).encode("utf-8"))
                    buf = []
                    if out:
                        yield out
            yield z.compress("".join(buf).encode("utf-8")) + z.flush()
        return Response(gz(), mimetype="application/xml", headers={"Content-Encoding": "gzip"})
    return Response(gen(), mimetype="application/xml")


def live_play(u, pw, f):
    p = C.profile_by_slug(u)
    if not p or pw != C.OUT_PASS:
        abort(401)
    sid, _, ext = f.partition(".")
    if not sid.isdigit():
        abort(404)
    ext = ext if ext in ("ts", "m3u8") else "ts"
    sid = int(sid)
    now = int(time.time())
    if sid >= FA_BASE:
        film, s, e = fa_now(p["id"], now)
        if not film:
            abort(404)
        prov = C.prov_get(film["provider_id"] or 1)
        if not prov:
            abort(404)
        C.X("insert into livetv_plays(profile_id,ch_id,ts) values(?,?,?)", p["id"], sid, now)
        raw = int(film["ext_id"]) - (prov["base"] or 0)
        return redirect(f"{prov['url'].rstrip('/')}/movie/{prov['user']}/{prov['pass']}/{raw}.{film['ext'] or 'mkv'}", 302)
    cid = base_id(sid)
    r = C.Q("select provider_id, raw_id from livetv_ch where id=?", cid)
    if not r:
        abort(404)
    prov = C.prov_get(r[0]["provider_id"])
    if not prov or not prov["enabled"]:
        abort(404)
    C.X("insert into livetv_plays(profile_id,ch_id,ts) values(?,?,?)", p["id"], cid, now)
    return redirect(f"{prov['url'].rstrip('/')}/live/{prov['user']}/{prov['pass']}/{r[0]['raw_id']}.{ext}", 302)


# ---------- gezondheidscontrole ----------
def viewer_recent(now):
    since = now - 4 * 3600
    return bool(C.Q("select 1 from plays where ts>? limit 1", since) or C.Q("select 1 from livetv_plays where ts>? limit 1", since))


def line_ok_for_test(prov, allow_single):
    ui = fresh_ui(prov)
    active = C.inum(ui.get("active_cons"))
    ml = prov["max_lines"] or C.inum(ui.get("max_connections")) or 1
    if active > 0:
        return False, "kijker actief"
    if active >= ml - 1 and not (ml == 1 and allow_single):
        return False, "te weinig vrije lijnen"
    return True, ""


def probe(prov, raw):
    url = f"{prov['url'].rstrip('/')}/live/{prov['user']}/{prov['pass']}/{raw}.ts"
    try:
        r = requests.head(url, timeout=2, allow_redirects=False, headers=UA)
        st = r.status_code
        r.close()
        if st in (405, 501):
            r = requests.get(url, timeout=2, allow_redirects=False, headers=UA, stream=True)
            st = r.status_code
            r.close()  # direct dicht: alleen de status telt
    except requests.Timeout:
        return "fail"
    except Exception:  # noqa: BLE001
        return "fail"
    if st in (401, 403, 429, 458, 509, 503):
        return "busy"  # lijn bezet of geweigerd: niets concluderen, stoppen voor vannacht
    return "ok" if st < 400 else "fail"


def health_window(lt=None):
    lt = lt or time.localtime()
    return 3 <= lt.tm_hour < 6


def health_tick(force_window=False):
    if not health_master():
        return "uit"
    if not force_window and not health_window():
        return "buiten venster"
    now = int(time.time())
    night = time.strftime("%Y-%m-%d")
    log = get_info("hlog", 0)
    if log.get("night") != night:
        log = dict(night=night, done=0, ok=0, fail=0, note="")
    maxn = max(0, min(200, C.inum(C.cfg_get("livetv_health_max", "20"))))
    if log["done"] >= maxn:
        return "maximum bereikt"
    targets = [pv for pv in C.provs() if live_on(pv["id"]) and health_on(pv["id"]) and slot_of(pv) is not None]
    if not targets:
        return "niets aan"
    if viewer_recent(now):
        log["note"] = "overgeslagen: recent iets afgespeeld"
        set_info("hlog", 0, **log)
        return log["note"]
    if not C.sync_lock.acquire(blocking=False):
        return "ophalen bezig"
    allow1 = C.cfg_get("livetv_health_single") == "1"
    try:
        for pv in C.provs():  # geen enkele test als er bij welk abonnement dan ook gekeken wordt
            try:
                if C.inum(fresh_ui(pv).get("active_cons")) > 0:
                    log["note"] = "overgeslagen: kijker actief"
                    return log["note"]
            except Exception:  # noqa: BLE001
                log["note"] = "overgeslagen: user_info niet bereikbaar"
                return log["note"]
        for pv in targets:
            cands = C.Q("select distinct c.id, c.raw_id, c.fails from livetv_ch c join livetv_fav f on f.ch_id=c.id "
                        "where c.provider_id=? and c.removed_at is null and c.checked_at<? order by c.checked_at limit ?",
                        pv["id"], now - 20 * 3600, maxn - log["done"])
            for c in cands:
                if log["done"] >= maxn or not (force_window or health_window()):
                    return "klaar"
                ok, why = line_ok_for_test(pv, allow1)
                if not ok:
                    log["note"] = f"gestopt: {why}"
                    return log["note"]
                res = probe(pv, c["raw_id"])
                t = int(time.time())
                if res == "busy":
                    log["note"] = "gestopt: provider weigerde (lijn bezet?)"
                    return log["note"]
                log["done"] += 1
                if res == "ok":
                    log["ok"] += 1
                    C.X("update livetv_ch set fails=0, dead_at=null, checked_at=? where id=?", t, c["id"])
                else:
                    log["fail"] += 1
                    C.X("update livetv_ch set fails=fails+1, checked_at=?, dead_at=case when fails+1>=2 then coalesce(dead_at,?) "
                        "else dead_at end where id=?", t, t, c["id"])
                time.sleep(0 if force_window else 5)
        log["note"] = "klaar"
        return "klaar"
    finally:
        C.sync_lock.release()
        set_info("hlog", 0, **log)


def health_loop():
    time.sleep(90)
    while True:
        try:
            health_tick()
        except Exception as e:  # noqa: BLE001
            print(f"[livetv] gezondheidscontrole: {type(e).__name__}", flush=True)
        time.sleep(600)


# ---------- web-API ----------
def register(core):
    global C
    C = core
    con = core.db()
    con.executescript(SCHEMA)
    con.commit()
    con.close()
    core.EXT["after_sync"].append(after_sync)
    core.EXT["xtream"].append(xtream_hook)
    app = core.app
    rules = {r.rule for r in app.url_map.iter_rules()}
    if "/live/<u>/<pw>/<f>" not in rules:
        app.add_url_rule("/live/<u>/<pw>/<f>", "livetv_play", live_play)
    else:
        print("[livetv] /live/ bestaat al; niet opnieuw geregistreerd", flush=True)
    if "/xmltv.php" not in rules:
        app.add_url_rule("/xmltv.php", "livetv_xmltv", xmltv_out)
    else:
        print("[livetv] /xmltv.php bestaat al; niet opnieuw geregistreerd", flush=True)

    @app.get("/api/livetv/settings")
    def livetv_settings():
        p = core.cur_profile()
        out = []
        for pv in core.provs(False):
            n = core.Q("select count(*) from livetv_ch where provider_id=? and removed_at is null", pv["id"])[0][0]
            out.append(dict(id=pv["id"], name=pv["name"], enabled=bool(pv["enabled"]), on=live_on(pv["id"]),
                            health=health_on(pv["id"]), epg_url=core.cfg_get(f"livetv_epgurl_{pv['id']}", ""),
                            channels=n, slot_ok=slot_of(pv) is not None,
                            sync=get_info("sync", pv["id"]), epg=get_info("epg", pv["id"])))
        dead = [dict(id=r["id"], name=r["cname"], since=r["dead_at"], fails=r["fails"]) for r in
                core.Q("select id,cname,dead_at,fails from livetv_ch where dead_at is not null and removed_at is null order by cname")]
        return jsonify(providers=out, master=master_on(), health_all=health_master(), health_max=core.inum(core.cfg_get("livetv_health_max", "20")),
                       health_single=core.cfg_get("livetv_health_single") == "1", hlog=get_info("hlog", 0),
                       fa=fa_cfg(p["id"]), fa_films=len(fa_films(p["id"])), busy=manual["busy"] or core.sync_lock.locked(),
                       profile=dict(id=p["id"], name=p["name"], slug=p["slug"]), out_pass=core.OUT_PASS, dead=dead)

    @app.post("/api/livetv/provider/<int:pid>")
    def livetv_prov(pid):
        if not core.prov_get(pid):
            abort(404)
        d = request.get_json(force=True) or {}
        if "on" in d:
            core.cfg_set(f"livetv_on_{pid}", "1" if d["on"] else "0")
        if "health" in d:
            core.cfg_set(f"livetv_health_{pid}", "1" if d["health"] else "0")
        if "epg_url" in d:
            u = (d.get("epg_url") or "").strip()
            if u and not u.startswith(("http://", "https://")):
                return jsonify(ok=False, error="De EPG-URL moet met http:// of https:// beginnen")
            core.cfg_set(f"livetv_epgurl_{pid}", u)
        return jsonify(ok=True)

    @app.post("/api/livetv/global")
    def livetv_global():
        d = request.get_json(force=True) or {}
        if "master" in d:
            core.cfg_set("livetv_master", "1" if d["master"] else "0")
        if "health_all" in d:
            core.cfg_set("livetv_health_all", "1" if d["health_all"] else "0")
        if "health_max" in d:
            core.cfg_set("livetv_health_max", max(0, min(200, core.inum(d["health_max"]))))
        if "health_single" in d:
            core.cfg_set("livetv_health_single", "1" if d["health_single"] else "0")
        return jsonify(ok=True)

    @app.post("/api/livetv/refresh")
    def livetv_refresh():
        d = request.get_json(force=True) or {}
        if core.sync_lock.locked():
            return jsonify(ok=False, error="Er wordt al opgehaald; probeer het zo opnieuw")
        threading.Thread(target=manual_refresh, args=(core.inum(d.get("id")) or None,), daemon=True).start()
        return jsonify(ok=True)

    @app.post("/api/livetv/filmavond")
    def livetv_fa():
        p = core.cur_profile()
        d = request.get_json(force=True) or {}
        cur = fa_cfg(p["id"])
        for k in ("on", "days", "time", "per"):
            if k in d:
                cur[k] = d[k]
        core.cfg_set(f"livetv_fa_{p['id']}", json.dumps(cur))
        return jsonify(ok=True, fa=fa_cfg(p["id"]))

    @app.post("/api/livetv/dead/clear")
    def livetv_dead_clear():
        d = request.get_json(force=True) or {}
        if d.get("id"):
            core.X("update livetv_ch set dead_at=null, fails=0 where id=?", core.inum(d["id"]))
        else:
            core.X("update livetv_ch set dead_at=null, fails=0")
        return jsonify(ok=True)

    @app.get("/api/livetv/guide")
    def livetv_guide():
        p = core.cur_profile()
        a = request.args
        enabled = any(live_on(x["id"]) for x in core.provs())
        rows = sorted_rows(p, chan_rows(p))
        show_hidden = a.get("hidden") == "1"
        catlist, seen = [], {}
        for r in rows:
            if r["cat_id"] not in seen:
                seen[r["cat_id"]] = len(catlist)
                catlist.append(dict(id=r["cat_id"], name=r["catname"], orig=r["ocatname"], lang=r["lang"], n=0, off=0,
                                    renamed=0, hidden=bool(r["hcat"])))
            c = catlist[seen[r["cat_id"]]]
            c["n"] += 1
            c["off"] += bool(r["hch"])
            c["renamed"] += r["cname"] != r["ocname"]
        cat, q, only = a.get("cat", ""), core.norm(a.get("q", "")), a.get("only", "")
        sel = [r for r in rows if show_hidden or not (r["hcat"] or r["hch"])]
        if cat == "fav" or only == "fav":
            sel = [r for r in sel if r["fav"]]
        elif cat == "dead":
            sel = [r for r in sel if r["dead_at"]]
        elif cat:
            sel = [r for r in sel if str(r["cat_id"]) == cat]
        if q:
            sel = [r for r in sel if all(w in core.norm(r["cname"] + " " + r["ocname"]) for w in q.split())]
        if not cat and not q:  # favorieten bovenaan
            sel = [r for r in sel if r["fav"]] + [r for r in sel if not r["fav"]]
        off, per = core.inum(a.get("offset")), 100
        page = sel[off:off + per]
        now = int(time.time())
        nn = now_next([r["id"] for r in page], now)
        chans = [dict(id=r["id"], name=r["cname"], orig=r["name"], cat=r["catname"], cat_id=r["cat_id"], icon=r["icon"], fav=bool(r["fav"]),
                      hidden=bool(r["hch"]), hcat=bool(r["hcat"]), dead=bool(r["dead_at"]),
                      progs=nn.get(r["id"], [])) for r in page]
        fa = None
        if fa_visible(p):
            pr = [dict(start=s, stop=e, title=t) for s, e, t, _ in fa_progs(p["id"], now, now + 2 * DAY)[:2]]
            fa = dict(id=FA_BASE + p["id"], progs=pr)
        return jsonify(enabled=enabled, cats=catlist, chans=chans, total=len(sel), fa=fa, now=now,
                       favs=sum(1 for r in rows if r["fav"]), dead=sum(1 for r in rows if r["dead_at"]))

    @app.get("/api/livetv/cat/<int:cid>")
    def livetv_cat_detail(cid):
        p = core.cur_profile()
        rows = sorted_rows(p, [r for r in chan_rows(p) if r["cat_id"] == cid])
        if not rows:
            abort(404)
        r0 = rows[0]
        return jsonify(id=cid, name=r0["catname"], orig=r0["ocatname"], hidden=bool(r0["hcat"]),
                       chans=[dict(id=r["id"], name=r["cname"], orig=r["ocname"], icon=r["icon"], fav=bool(r["fav"]),
                                   hidden=bool(r["hch"]), dead=bool(r["dead_at"])) for r in rows])

    @app.post("/api/livetv/rename")
    def livetv_rename():
        """Eigen naam voor een kanaal of lijst. Leeg of gelijk aan het origineel = terug naar het origineel."""
        p = core.cur_profile()
        d = request.get_json(force=True) or {}
        kind = d.get("kind") if d.get("kind") in ("cat", "ch") else None
        if not kind:
            abort(400)
        ref = core.inum(d.get("id"))
        col, table = ("name", "livetv_cat") if kind == "cat" else ("cname", "livetv_ch")
        row = core.Q(f"select {col} from {table} where id=?", ref)
        if not row:
            abort(404)
        name = " ".join(str(d.get("name") or "").split())[:120]
        if not name or name == row[0][0]:
            core.X("delete from livetv_name where profile_id=? and kind=? and ref=?", p["id"], kind, ref)
        else:
            core.X("insert or replace into livetv_name values(?,?,?,?)", p["id"], kind, ref, name)
        return jsonify(ok=True)

    @app.post("/api/livetv/restore")
    def livetv_restore():
        """Originele namen terug: van een hele lijst (lijstnaam en kanalen) of, zonder cat, van alles."""
        p = core.cur_profile()
        d = request.get_json(force=True) or {}
        if d.get("cat") is not None:
            cid = core.inum(d["cat"])
            core.X("delete from livetv_name where profile_id=? and ((kind='cat' and ref=?) or "
                   "(kind='ch' and ref in (select id from livetv_ch where cat_id=?)))", p["id"], cid, cid)
        else:
            core.X("delete from livetv_name where profile_id=?", p["id"])
        return jsonify(ok=True)

    @app.post("/api/livetv/hidden")
    def livetv_hidden():
        p = core.cur_profile()
        d = request.get_json(force=True) or {}
        kind = d.get("kind") if d.get("kind") in ("cat", "ch") else None
        if not kind:
            abort(400)
        ids = [core.inum(x) for x in (d.get("ids") or [d.get("id")])]
        con = core.db()
        for i in ids:
            if d.get("hidden"):
                con.execute("insert or ignore into livetv_hidden values(?,?,?)", (p["id"], kind, i))
            else:
                con.execute("delete from livetv_hidden where profile_id=? and kind=? and ref=?", (p["id"], kind, i))
        con.commit()
        con.close()
        return jsonify(ok=True)

    @app.post("/api/livetv/fav")
    def livetv_fav():
        p = core.cur_profile()
        d = request.get_json(force=True) or {}
        cid = core.inum(d.get("id"))
        if d.get("fav"):
            core.X("insert or ignore into livetv_fav values(?,?,?)", p["id"], cid, int(time.time()))
        else:
            core.X("delete from livetv_fav where profile_id=? and ch_id=?", p["id"], cid)
        return jsonify(ok=True)

    if __import__("os").environ.get("NO_SYNC") != "1":
        threading.Thread(target=health_loop, daemon=True).start()
