"""Versies: herkent kwaliteit/taal per titel, groepeert dubbelen en toont per profiel (optioneel) alleen de beste versie.
Daarnaast: handmatig TMDB-id koppelen en een instelbare lijst ruiswoorden voor de TMDB-titel.

Tabellen (voorvoegsel versions_):
  versions_item(item_id pk, group_key, quality, quality_rank, lang_tag, tags, src)  voorberekend na elke sync
  versions_prefs(profile_id pk, one_per_title, crit, langs, quals)                   voorkeuren per profiel
  versions_hide(profile_id, item_id)   verliezers per profiel (alleen gevuld als 'Eén versie per titel' aan staat)
  versions_sig(profile_id pk, sig)     handtekening waarmee versions_hide wordt ververst
Geen aanpassingen in app.py: er wordt gemonkeypatcht op core.dedupe, core.tmdb_title en core.enrich_batch."""
import hashlib
import json
import re
import threading
import time

from flask import abort, has_request_context, jsonify, request

C = None  # core (module app)

DEF_LANGS = ["NL", "MULTI", "NL-SUB", "EN"]
DEF_QUALS = ["4K", "1080P", "720P", "HD", "SD"]
DEF_CRIT = ["lang", "quality"]
QRANK = {"4K": 4, "1080P": 3, "720P": 2, "HD": 2, "SD": 1, "": 0}

_B = r"(?<![A-Za-z0-9])"
_E = r"(?![A-Za-z0-9])"
RX_4K = re.compile(_B + r"(?:4k|uhd|2160p?)" + _E, re.I)
RX_1080 = re.compile(_B + r"(?:1080[pi]|fhd|full[ ._-]?hd)" + _E, re.I)
RX_720 = re.compile(_B + r"(?:720p|hd720)" + _E, re.I)
RX_HD = re.compile(_B + r"hd" + _E, re.I)
RX_SD = re.compile(_B + r"(?:sd|480p|576p)" + _E, re.I)
RX_HDR = re.compile(_B + r"(?:hdr(?:10\+?)?|hlg)" + _E, re.I)
RX_DV = re.compile(_B + r"(?:dolby[ ._-]?vision|dovi|dv)" + _E, re.I)
RX_HEVC = re.compile(_B + r"(?:hevc|h[ ._-]?265|x265)" + _E, re.I)
RX_SUB = re.compile(r"(?:" + _B + r"nl[ ._-]?subs?(?:bed|titled)?" + _E + r"|ondertitel|" + _B + r"nl[ ._-]?ond" + _E
                    + r"|dutch[ ._-]?subs?|" + _B + r"subs?[ ._-]?nl" + _E + r")", re.I)
RX_MULTI = re.compile(_B + r"multi(?:[ ._-]?(?:audio|lang\w*|sub\w*))?" + _E, re.I)
RX_NL_NAME = re.compile(r"(?<![A-Za-z])NL(?![A-Za-z])|nederlands\w*|dutch[ ._-]?audio", re.I)
RX_NL_CS = re.compile(r"(?<![A-Za-z])NL(?![A-Za-z])")
RX_EN_NAME = re.compile(r"(?:^|[\[(|│┃])\s*(?:EN|ENG)\s*(?:$|[\])|│┃:\-])")
# kwaliteits- en taallabels die niet bij de titel horen (alleen voor de groepssleutel)
RX_STRIP = re.compile(_B + r"(?:4k|uhd|2160p?|1080[pi]?|fhd|full[ ._-]?hd|720p|480p|hd|hevc|h[ ._-]?265|x265|x264|hdr(?:10\+?)?|"
                      r"dolby[ ._-]?vision|dovi|dv|multi|nl[ ._-]?subs?)" + _E, re.I)
RX_NL_STRIP = re.compile(r"(?<![A-Za-z])NL(?![A-Za-z])")
LANG_BLOCK = {"HD", "SD", "TV", "XX", "UK", "US", "GB"}
LANG_MAP = {"UK": "EN", "US": "EN", "GB": "EN", "ENG": "EN", "NLD": "NL", "NED": "NL"}

_rlock = threading.Lock()      # herberekenen hides
_ilock = threading.Lock()      # refresh_items
_ok = {}                       # pid -> (tijd, sig) kleine cache zodat niet elke aanvraag alles controleert
_noise = {"ts": 0, "raw": None, "rx": []}


# ---------- afleiden ----------
def quality_of(text):
    if RX_4K.search(text):
        q = "4K"
    elif RX_1080.search(text):
        q = "1080P"
    elif RX_720.search(text):
        q = "720P"
    elif RX_HD.search(text):
        q = "HD"
    elif RX_SD.search(text):
        q = "SD"
    else:
        q = ""
    tags = []
    if RX_HDR.search(text):
        tags.append("HDR")
    if RX_DV.search(text):
        tags.append("DV")
    if RX_HEVC.search(text):
        tags.append("HEVC")
    return q, tags


def lang_tag_of(name, cat_name):
    name, cat_name = name or "", cat_name or ""
    both = f"{name} {cat_name}"
    if RX_SUB.search(both):
        return "NL-SUB"
    if RX_MULTI.search(both):
        return "MULTI"
    if RX_NL_NAME.search(name):
        return "NL"
    cl = C.lang_of(cat_name)
    cl = LANG_MAP.get(cl, cl)
    if cl == "NL" or cl == "EN":
        return cl
    if re.fullmatch(r"[A-Z]{2}", cl) and cl not in LANG_BLOCK:
        return cl
    if RX_EN_NAME.search(name):
        return "EN"
    return ""


def title_key(kind, name, year, tmdb_id, iid):
    if tmdb_id:
        return f"t:{kind}:{tmdb_id}"
    t = RX_NL_STRIP.sub(" ", RX_STRIP.sub(" ", C.tmdb_title(name or "")))
    n = C.norm(t)
    if not n:
        return f"u:{iid}"
    y = year or C.year_from_name(name or "") or ""
    return f"n:{kind}:{n}|{y}"


def derive(kind, name, cat_name, year, tmdb_id, iid):
    q, tags = quality_of(f"{name or ''} {cat_name or ''}")
    return (title_key(kind, name, year, tmdb_id, iid), q, QRANK.get(q, 0), lang_tag_of(name, cat_name), ",".join(tags))


# ---------- ruiswoorden voor tmdb_title ----------
def noise_list():
    try:
        v = json.loads(C.cfg_get("versions_noise", "[]") or "[]")
        return [str(x) for x in v if str(x).strip()]
    except (ValueError, TypeError):
        return []


def noise_rx():
    now = time.time()
    if now - _noise["ts"] > 5:
        raw = C.cfg_get("versions_noise", "[]")
        if raw != _noise["raw"]:
            rx = []
            for w in noise_list():
                try:
                    rx.append(re.compile(r"(?<![A-Za-z0-9])" + re.escape(w.strip()) + r"(?![A-Za-z0-9])", re.I))
                except re.error:
                    pass
            _noise["raw"], _noise["rx"] = raw, rx
        _noise["ts"] = now
    return _noise["rx"]


# ---------- voorkeuren ----------
def norm_lang(x):
    x = re.sub(r"[\s_]+", "-", str(x).strip().upper())
    return "NL-SUB" if x in ("NLSUB", "NL-SUBS", "NLSUBS") else LANG_MAP.get(x, x)


def norm_qual(x):
    x = str(x).strip().upper().replace(" ", "")
    return {"UHD": "4K", "2160P": "4K", "FHD": "1080P", "1080": "1080P", "720": "720P"}.get(x, x)


def clean_list(v, fn, default):
    out = []
    for x in (v if isinstance(v, list) else str(v or "").split(",")):
        x = fn(x)
        if x and x not in out:
            out.append(x)
    return out or list(default)


def get_prefs(pid):
    r = C.Q("select * from versions_prefs where profile_id=?", pid) if pid else []
    if not r:
        return dict(one=False, crit=list(DEF_CRIT), langs=list(DEF_LANGS), quals=list(DEF_QUALS))
    r = r[0]

    def js(k, d):
        try:
            v = json.loads(r[k])
            return v if isinstance(v, list) and v else list(d)
        except (ValueError, TypeError):
            return list(d)
    crit = js("crit", DEF_CRIT)
    if sorted(crit) != ["lang", "quality"]:
        crit = list(DEF_CRIT)
    return dict(one=bool(r["one_per_title"]), crit=crit, langs=js("langs", DEF_LANGS), quals=js("quals", DEF_QUALS))


def make_score(prefs):
    langs, quals = prefs["langs"], prefs["quals"]
    unk_q = quals.index("SD") - 0.5 if "SD" in quals else len(quals)

    def lr(x):
        return langs.index(x) if x in langs else len(langs)

    def qr(x):
        return unk_q if x == "" else (quals.index(x) if x in quals else len(quals))

    def score(lang, qual, tags, provider_id, iid):
        parts = {"lang": lr(lang), "quality": qr(qual)}
        t = (tags or "").split(",")
        return tuple(parts[c] for c in prefs["crit"]) + (-sum(1 for x in ("HDR", "DV") if x in t), provider_id or 0, iid)
    return score


# ---------- voorberekende tabel ----------
def bump_gen():
    C.cfg_set("versions_gen", str(time.time_ns()))
    _ok.clear()


def refresh_items():
    """Incrementeel: alleen nieuwe of gewijzigde items (naam, categorie, tmdb_id, jaar) worden opnieuw afgeleid."""
    with _ilock:
        con = C.db()
        try:
            nh = hashlib.md5(C.cfg_get("versions_noise", "[]").encode()).hexdigest()
            changed = 0
            if C.cfg_get("versions_noise_h", "") != nh:
                con.execute("update versions_item set src=''")
                con.execute("insert or replace into meta values('versions_noise_h',?)", (nh,))
                con.commit()
                _noise["ts"] = 0
            changed += con.execute("delete from versions_item where item_id not in (select id from items)").rowcount
            rows = con.execute(
                "select * from (select i.id, i.kind, i.name, i.cat_name, i.year, i.tmdb_id, "
                "ifnull(i.name,'')||'|'||ifnull(i.cat_name,'')||'|'||ifnull(i.tmdb_id,'')||'|'||ifnull(i.year,'') as src, "
                "v.src as vsrc, v.item_id as vid from items i left join versions_item v on v.item_id=i.id) "
                "where vid is null or vsrc is not src").fetchall()
            batch = []
            for r in rows:
                gk, q, qr, lg, tg = derive(r["kind"], r["name"], r["cat_name"], r["year"], r["tmdb_id"], r["id"])
                batch.append((r["id"], gk, q, qr, lg, tg, r["src"]))
                if len(batch) >= 5000:
                    con.executemany("insert or replace into versions_item values(?,?,?,?,?,?,?)", batch)
                    con.commit()
                    batch = []
            if batch:
                con.executemany("insert or replace into versions_item values(?,?,?,?,?,?,?)", batch)
            con.commit()
            changed += len(rows)
        finally:
            con.close()
    if changed:
        bump_gen()
    return changed


def sig_of(pid, prefs):
    hid = C.Q("select kind||':'||cat_id k from hidden where profile_id=? order by 1", pid)
    en = C.Q("select id from providers where enabled=1 order by id")
    raw = "|".join([C.cfg_get("versions_gen", ""), ",".join(str(r[0]) for r in en), json.dumps(prefs, sort_keys=True),
                    ",".join(r[0] for r in hid)])
    return hashlib.md5(raw.encode()).hexdigest()


def recompute(pid, prefs, sig):
    score = make_score(prefs)
    con = C.db()
    try:
        hidden = {(r[0], r[1]) for r in con.execute("select kind, cat_id from hidden where profile_id=?", (pid,))}
        groups = {}
        for r in con.execute(
                "select v.item_id, v.group_key, v.quality, v.lang_tag, v.tags, i.provider_id, i.kind, i.cat_id "
                "from versions_item v join items i on i.id=v.item_id where i.removed_at is null "
                "and i.provider_id in (select id from providers where enabled=1)"):
            if (r[6], r[7]) in hidden:
                continue
            groups.setdefault(r[1], []).append((score(r[3], r[2], r[4], r[5], r[0]), r[0]))
        losers = []
        for g in groups.values():
            if len(g) > 1:
                g.sort()
                losers.extend((pid, x[1]) for x in g[1:])
        con.execute("delete from versions_hide where profile_id=?", (pid,))
        con.executemany("insert or ignore into versions_hide values(?,?)", losers)
        con.execute("insert or replace into versions_sig values(?,?)", (pid, sig))
        con.commit()
    finally:
        con.close()


def ensure_hides(pid, prefs):
    now = time.time()
    c = _ok.get(pid)
    if c and now - c[0] < 3:
        return
    sig = sig_of(pid, prefs)
    st = C.Q("select sig from versions_sig where profile_id=?", pid)
    if not st or st[0][0] != sig:
        with _rlock:
            st = C.Q("select sig from versions_sig where profile_id=?", pid)
            if not st or st[0][0] != sig:
                recompute(pid, prefs, sig)
    _ok[pid] = (now, sig)


# ---------- haken ----------
def item_filter(pid, kind):
    try:
        p = get_prefs(pid)
        if not p["one"]:
            return None
        ensure_hides(pid, p)
        return ("not exists(select 1 from versions_hide vh where vh.profile_id=? and vh.item_id=i.id)", [pid])
    except Exception:  # noqa: BLE001
        return None


def jitem_hook(r):
    out = {"tmdb_id": r["tmdb_id"]}
    v = C.Q("select v.quality, v.lang_tag, v.tags, (select count(*) from versions_item v2 join items i2 on i2.id=v2.item_id "
            "where v2.group_key=v.group_key and i2.removed_at is null and i2.provider_id in "
            "(select id from providers where enabled=1)) n from versions_item v where v.item_id=?", r["id"])
    if v:
        v = v[0]
        out.update(quality=v["quality"], lang_tag=v["lang_tag"], tags=[t for t in (v["tags"] or "").split(",") if t],
                   versions=max(1, v["n"]))
    else:
        _, q, _, lg, tg = derive(r["kind"], r["name"], r["cat_name"], r["year"], r["tmdb_id"], r["id"])
        out.update(quality=q, lang_tag=lg, tags=[t for t in tg.split(",") if t], versions=1)
    return out


def req_pid():
    try:
        if has_request_context():
            slug = request.args.get("username")
            p = C.profile_by_slug(slug) if slug else C.cur_profile()
            return p["id"] if p else None
    except Exception:  # noqa: BLE001
        pass
    return None


def dedupe(rows):
    """Zelfde titel maar één keer, en wel de beste versie volgens het profiel (taal/kwaliteit)."""
    score = make_score(get_prefs(req_pid()))
    best, order = {}, []
    for r in rows:
        gk, q, _, lg, tg = derive(r["kind"], r["name"], r["cat_name"], r["year"], r["tmdb_id"], r["id"])
        s = score(lg, q, tg, r["provider_id"], r["id"])
        cur = best.get(gk)
        if cur is None:
            best[gk] = (s, r)
            order.append(gk)
        elif s < cur[0]:
            best[gk] = (s, r)
    return [best[g][1] for g in order]


# ---------- TMDB handmatig ----------
def _tmdb_fields(d):
    date = (d.get("release_date") or d.get("first_air_date") or "")[:4]
    poster = f"https://image.tmdb.org/t/p/w342{d['poster_path']}" if d.get("poster_path") else None
    return (date if date.isdigit() else None), poster, (C.fnum(d.get("vote_average")) or None)


def register(core):
    global C
    C = core
    con = core.db()
    con.executescript("""
    create table if not exists versions_item(item_id integer primary key, group_key text, quality text,
      quality_rank integer, lang_tag text, tags text, src text);
    create index if not exists versions_item_g on versions_item(group_key);
    create table if not exists versions_prefs(profile_id integer primary key, one_per_title integer default 0,
      crit text, langs text, quals text);
    create table if not exists versions_hide(profile_id integer, item_id integer, primary key(profile_id, item_id)) without rowid;
    create table if not exists versions_sig(profile_id integer primary key, sig text);
    """)
    con.commit()
    con.close()

    # tmdb_title krijgt extra opschoning (instelbare ruiswoorden); core.dedupe kiest de beste versie
    orig_title = core.tmdb_title

    def tmdb_title(name):
        t = orig_title(name)
        try:
            n = t
            for rx in noise_rx():
                n = rx.sub(" ", n)
            n = RX_NL_STRIP.sub(" ", RX_STRIP.sub(" ", n))
            n = re.sub(r"\s+", " ", n).strip(" -:|│┃｜")
            return n or t
        except Exception:  # noqa: BLE001
            return t
    core.tmdb_title = tmdb_title
    core.dedupe = dedupe

    orig_enrich = core.enrich_batch

    def enrich_batch(*a, **k):
        n = orig_enrich(*a, **k)
        if n:
            try:
                refresh_items()
            except Exception:  # noqa: BLE001
                pass
        return n
    core.enrich_batch = enrich_batch

    def after_sync():
        refresh_items()
    core.EXT["after_sync"].append(after_sync)
    core.EXT["item_filters"].append(item_filter)
    core.EXT["jitem"].append(jitem_hook)

    # wijzigingen aan verborgen categorieën of abonnementen direct laten doorwerken
    for ep in ("api_hidden", "api_prov_new", "api_prov_edit", "api_prov_del"):
        f = core.app.view_functions.get(ep)
        if f:
            def mk(f):
                def w(*a, **k):
                    try:
                        return f(*a, **k)
                    finally:
                        _ok.clear()
                w.__name__ = f.__name__
                return w
            core.app.view_functions[ep] = mk(f)

    threading.Thread(target=lambda: _safe(refresh_items), daemon=True).start()

    # ---------- API ----------
    @core.app.get("/api/versions/prefs")
    def api_v_prefs():
        profs = []
        for p in core.Q("select id,name from profiles order by id"):
            pr = get_prefs(p["id"])
            profs.append(dict(id=p["id"], name=p["name"], one=pr["one"], crit=",".join(pr["crit"]),
                              langs=pr["langs"], quals=pr["quals"]))
        tot = core.Q("select count(*) from versions_item")[0][0]
        grp = core.Q("select count(*), coalesce(sum(n>1),0) from (select count(*) n from versions_item v join items i on i.id=v.item_id "
                     "where i.removed_at is null group by v.group_key)")[0]
        return jsonify(profiles=profs, noise=noise_list(), tmdb=core.tmdb_enabled(),
                       stats=dict(items=tot, groups=grp[0], multi=grp[1]))

    @core.app.post("/api/versions/prefs")
    def api_v_prefs_set():
        d = request.get_json(force=True)
        pid = int(d.get("profile_id") or 0)
        if not core.Q("select 1 from profiles where id=?", pid):
            abort(404)
        cur = get_prefs(pid)
        one = cur["one"] if "one" not in d else bool(d["one"])
        crit = cur["crit"]
        if "crit" in d:
            c = [x for x in (d["crit"] if isinstance(d["crit"], list) else str(d["crit"]).split(",")) if x in ("lang", "quality")]
            if sorted(c) == ["lang", "quality"]:
                crit = c
        langs = clean_list(d["langs"], norm_lang, DEF_LANGS) if "langs" in d else cur["langs"]
        quals = clean_list(d["quals"], norm_qual, DEF_QUALS) if "quals" in d else cur["quals"]
        core.X("insert or replace into versions_prefs values(?,?,?,?,?)", pid, 1 if one else 0, json.dumps(crit),
               json.dumps(langs), json.dumps(quals))
        _ok.clear()
        return jsonify(ok=True)

    @core.app.get("/api/versions/item/<int:iid>")
    def api_v_item(iid):
        p = core.cur_profile()
        row = core.Q("select * from items where id=?", iid)
        if not row:
            abort(404)
        r0 = row[0]
        v = core.Q("select group_key from versions_item where item_id=?", iid)
        gk = v[0][0] if v else derive(r0["kind"], r0["name"], r0["cat_name"], r0["year"], r0["tmdb_id"], iid)[0]
        rows = core.Q("select i.id, i.name, i.cat_name, i.provider_id, i.year, v.quality, v.lang_tag, v.tags from versions_item v "
                      "join items i on i.id=v.item_id where v.group_key=? and i.removed_at is null and i.provider_id in "
                      "(select id from providers where enabled=1)", gk)
        score = make_score(get_prefs(p["id"]))
        out = sorted(rows, key=lambda r: score(r["lang_tag"], r["quality"], r["tags"], r["provider_id"], r["id"]))
        return jsonify(group=gk, versions=[dict(id=r["id"], name=r["name"], cat=r["cat_name"], provider=core.prov_name(r["provider_id"]),
                                                 quality=r["quality"], lang_tag=r["lang_tag"], tags=[t for t in (r["tags"] or "").split(",") if t],
                                                 current=r["id"] == iid, best=i == 0) for i, r in enumerate(out)])

    @core.app.get("/api/versions/tmdb_search")
    def api_v_tsearch():
        q = (request.args.get("q") or "").strip()
        kind = request.args.get("kind")
        if not q or not core.tmdb_enabled():
            return jsonify(ok=False, error="Geen TMDB-sleutel ingesteld" if q else "Geen zoekterm", results=[])
        try:
            res = core.tmdb("/search/movie" if kind == "vod" else "/search/tv", query=core.tmdb_title(q) or q,
                            include_adult="false").get("results", [])[:8]
        except Exception as e:  # noqa: BLE001
            return jsonify(ok=False, error=type(e).__name__, results=[])
        return jsonify(ok=True, results=[dict(id=x.get("id"), title=x.get("title") or x.get("name"),
                                              year=((x.get("release_date") or x.get("first_air_date") or "")[:4]),
                                              rating=core.fnum(x.get("vote_average"))) for x in res])

    @core.app.post("/api/versions/tmdb")
    def api_v_tmdb():
        d = request.get_json(force=True)
        iid = int(d.get("item_id") or 0)
        row = core.Q("select * from items where id=?", iid)
        if not row:
            abort(404)
        r0 = row[0]
        m = re.search(r"\d+", str(d.get("tmdb") or ""))
        tid = int(m.group()) if m else 0
        ids = [iid]
        if d.get("group", True):
            v = core.Q("select group_key from versions_item where item_id=?", iid)
            if v:
                ids = [x[0] for x in core.Q("select item_id from versions_item where group_key=?", v[0][0])] or [iid]
        year = poster = rating = None
        title = ""
        if tid:
            if not core.tmdb_enabled():
                return jsonify(ok=False, error="Geen TMDB-sleutel ingesteld")
            try:
                data = core.tmdb(f"/{'movie' if r0['kind'] == 'vod' else 'tv'}/{tid}")
            except Exception:  # noqa: BLE001
                return jsonify(ok=False, error="TMDB kent dit id niet (of is niet bereikbaar)")
            year, poster, rating = _tmdb_fields(data)
            title = data.get("title") or data.get("name") or ""
        con = core.db()
        try:
            for i in ids:
                if tid:
                    con.execute("update items set tmdb_id=?, tmdb_try=?, year=coalesce(?,year), poster=coalesce(?,poster), "
                                "rating=coalesce(?,rating) where id=?", (tid, int(time.time()), year, poster, rating, i))
                else:  # ontkoppelen: de automatische zoekactie mag het opnieuw proberen
                    con.execute("update items set tmdb_id=null, tmdb_try=0 where id=?", (i,))
            con.commit()
        finally:
            con.close()
        if tid and poster:
            for i in ids:  # oude poster uit de cache halen
                for f in (core.DATA / "img" / str(i), core.DATA / "img" / f"{i}.none"):
                    try:
                        f.unlink()
                    except OSError:
                        pass
        refresh_items()
        return jsonify(ok=True, tmdb_id=tid or None, title=title, year=year, items=len(ids))

    @core.app.get("/api/versions/noise")
    def api_v_noise():
        return jsonify(noise=noise_list())

    @core.app.post("/api/versions/noise")
    def api_v_noise_set():
        d = request.get_json(force=True)
        lst = []
        for x in (d.get("noise") if isinstance(d.get("noise"), list) else str(d.get("noise") or "").splitlines()):
            x = str(x).strip()[:60]
            if x and x not in lst:
                lst.append(x)
        core.cfg_set("versions_noise", json.dumps(lst[:200], ensure_ascii=False))
        _noise["ts"] = 0
        n = 0
        if d.get("retry"):  # titels zonder TMDB-treffer opnieuw laten proberen met de nieuwe opschoning
            n = core.X("update items set tmdb_try=0 where tmdb_id is null and tmdb_try>0").rowcount
        threading.Thread(target=lambda: _safe(refresh_items), daemon=True).start()
        return jsonify(ok=True, count=len(lst), retry=n)


def _safe(fn):
    try:
        fn()
    except Exception:  # noqa: BLE001
        pass
