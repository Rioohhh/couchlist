"""Huishouden: kinderprofielen (leeftijdsgrens via TMDB), aanbevelingen, 'Populair in huis' en statistieken.

Tabellen (prefix hh_):
  hh_prof(profile_id, max_age)          leeftijdsgrens per profiel (0 = uit)
  hh_allow(profile_id, kind, ext_id)    handmatig vrijgegeven titels
  hh_meta(kind, tmdb_id, genres, ...)   TMDB-gegevens per titel (genres, taal, jaar, leeftijd), gecachet
"""
import os
import re
import threading
import time
from collections import Counter, defaultdict

import requests

DAY = 86400
AGES = (0, 6, 9, 12, 16)
ADULT_WORDS = ("xxx", "adult", "porn", "erotic", "erotiek", "18+")
ADULT_SQL = "(" + " and ".join(f"lower(coalesce(i.cat_name,'')) not like '%{w}%'" for w in ADULT_WORDS) + ")"
US_MAP = {"G": 0, "PG": 9, "PG-13": 12, "R": 17, "NC-17": 18, "TV-Y": 0, "TV-Y7": 6, "TV-G": 0,
          "TV-PG": 9, "TV-14": 14, "TV-MA": 18}
MIN_FETCH = 0.34  # ca. 3 aanvragen per seconde


def to_age(cert, us=False):
    c = (cert or "").strip().upper()
    if not c:
        return None
    if us:
        return US_MAP.get(c)
    if c in ("AL", "ALL"):
        return 0
    m = re.match(r"^(\d{1,2})\s*\+?$", c)
    return int(m.group(1)) if m else None


def pick_age(certs_by_country):
    """certs_by_country: {land: [certificaat, ...]} -> (leeftijd, tekst). NL gaat voor US."""
    for land, us in (("NL", False), ("US", True)):
        ages = [(to_age(c, us), c) for c in certs_by_country.get(land, [])]
        ages = [(a, c) for a, c in ages if a is not None]
        if ages:
            a, c = max(ages)
            return a, f"{land} {c}"
    return None, ""


def register(core):
    Q, X = core.Q, core.X
    app = core.app

    con = core.db()
    con.executescript("""
    create table if not exists hh_prof(profile_id integer primary key, max_age integer default 0);
    create table if not exists hh_allow(profile_id integer, kind text, ext_id text, primary key(profile_id, kind, ext_id));
    create table if not exists hh_meta(kind text, tmdb_id integer, genres text default '', lang text default '',
      year text default '', age integer, cert text default '', ok integer default 0, ts integer,
      primary key(kind, tmdb_id));
    """)
    con.commit()
    con.close()

    # ---------- instellingen ----------
    def max_age(pid):
        r = Q("select max_age from hh_prof where profile_id=?", pid)
        return int(r[0]["max_age"] or 0) if r else 0

    def kids():
        return [(r["profile_id"], r["max_age"]) for r in Q("select profile_id, max_age from hh_prof where max_age>0")]

    def flt(pid, kind):
        age = max_age(pid)
        if not age:
            return None
        sql = (f"({ADULT_SQL} and (exists(select 1 from hh_meta m where m.kind=i.kind and m.tmdb_id=i.tmdb_id "
               f"and m.age is not null and m.age<=?) or exists(select 1 from hh_allow a where a.profile_id=? "
               f"and a.kind=i.kind and a.ext_id=i.ext_id)))")
        return sql, [age, pid]

    core.EXT["item_filters"].append(flt)

    # ---------- TMDB: leeftijd + genres in één aanvraag ----------
    def fetch_meta(kind, tid):
        if kind == "vod":
            d = core.tmdb(f"/movie/{tid}", language="nl-NL", append_to_response="release_dates")
            certs = defaultdict(list)
            for res in (d.get("release_dates") or {}).get("results", []):
                for rd in res.get("release_dates", []):
                    if rd.get("certification"):
                        certs[res.get("iso_3166_1")].append(rd["certification"])
            yr = (d.get("release_date") or "")[:4]
        else:
            d = core.tmdb(f"/tv/{tid}", language="nl-NL", append_to_response="content_ratings")
            certs = defaultdict(list)
            for res in (d.get("content_ratings") or {}).get("results", []):
                if res.get("rating"):
                    certs[res.get("iso_3166_1")].append(res["rating"])
            yr = (d.get("first_air_date") or "")[:4]
        age, cert = pick_age(certs)
        genres = "|" + "|".join(g["name"] for g in d.get("genres", []) if g.get("name")) + "|"
        return dict(genres=genres if genres != "|" else "", lang=(d.get("original_language") or "").upper(),
                    year=yr if yr.isdigit() else "", age=age, cert=cert)

    _plock = threading.Lock()
    TODO = ("select i.kind kind, i.tmdb_id tid, max(case when exists(select 1 from state s where s.kind=i.kind "
            "and s.ext_id=i.ext_id and s.status in ('seen','want','bezig')) then 1 else 0 end) pr, "
            "max(max(i.new_date,i.upd_date)) sd from items i where i.removed_at is null and i.tmdb_id is not null "
            "and not exists(select 1 from hh_meta m where m.kind=i.kind and m.tmdb_id=i.tmdb_id and "
            "((m.ok=1 and m.ts>?) or (m.ok=0 and m.ts>?))) group by i.kind, i.tmdb_id order by pr desc, sd desc limit ?")

    def portion(budget=45, limit=300):
        """Haalt een portie TMDB-gegevens op (recent/nieuw eerst). Geeft het aantal verwerkte titels."""
        if not core.tmdb_enabled() or not _plock.acquire(blocking=False):
            return 0
        done = 0
        try:
            now = int(time.time())
            rows = Q(TODO, now - 180 * DAY, now - 7 * DAY, limit)
            t0 = time.time()
            con = core.db()
            try:
                for r in rows:
                    if time.time() - t0 > budget:
                        break
                    try:
                        m = fetch_meta(r["kind"], r["tid"])
                        ok = 1
                    except requests.HTTPError as e:
                        if e.response is not None and e.response.status_code == 404:
                            m, ok = dict(genres="", lang="", year="", age=None, cert=""), 0
                        else:
                            break
                    except Exception:  # noqa: BLE001  (limiet of netwerk: later verder)
                        time.sleep(20)
                        break
                    con.execute("insert or replace into hh_meta(kind,tmdb_id,genres,lang,year,age,cert,ok,ts) "
                                "values(?,?,?,?,?,?,?,?,?)",
                                (r["kind"], r["tid"], m["genres"], m["lang"], m["year"], m["age"], m["cert"], ok,
                                 int(time.time())))
                    con.commit()
                    done += 1
                    time.sleep(MIN_FETCH)
            finally:
                con.close()
        finally:
            _plock.release()
        return done

    core.EXT["after_sync"].append(lambda: portion(45))

    def bg():
        time.sleep(45)
        while True:
            try:
                n = portion(120)
            except Exception:  # noqa: BLE001
                n = 0
            time.sleep(30 if n else 900)

    if os.environ.get("NO_SYNC") != "1":
        threading.Thread(target=bg, daemon=True).start()

    # ---------- kinderprofiel: vrijgeven / beoordelen ----------
    def meta_of(kind, tid):
        if not tid:
            return None
        r = Q("select * from hh_meta where kind=? and tmdb_id=?", kind, tid)
        return r[0] if r else None

    def is_adult(cat_name):
        c = (cat_name or "").lower()
        return any(w in c for w in ADULT_WORDS)

    def jitem(row):
        ks = kids()
        if not ks:
            return {}
        m = meta_of(row["kind"], row["tmdb_id"])
        age = m["age"] if m else None
        out = []
        for pid, lim in ks:
            p = Q("select name from profiles where id=?", pid)
            if not p:
                continue
            allowed = bool(Q("select 1 from hh_allow where profile_id=? and kind=? and ext_id=?", pid, row["kind"], row["ext_id"]))
            adult = is_adult(row["cat_name"])
            visible = (not adult) and ((age is not None and age <= lim) or allowed)
            out.append(dict(pid=pid, name=p[0]["name"], max=lim, visible=visible, allowed=allowed, adult=adult))
        return dict(hh=dict(age=age, cert=(m["cert"] if m else ""), kids=out))

    core.EXT["jitem"].append(jitem)

    UNKNOWN_SQL = ("from items i left join hh_meta m on m.kind=i.kind and m.tmdb_id=i.tmdb_id "
                   "where i.removed_at is null and i.provider_id in (select id from providers where enabled=1) "
                   f"and {ADULT_SQL} and m.age is null "
                   "and not exists(select 1 from hh_allow a where a.profile_id=? and a.kind=i.kind and a.ext_id=i.ext_id) "
                   "and not exists(select 1 from hidden h where h.profile_id=? and h.kind=i.kind and h.cat_id=i.cat_id) "
                   "and not exists(select 1 from state s where s.profile_id=? and s.kind=i.kind and s.ext_id=i.ext_id and s.status='ignore')")

    @app.get("/api/household/settings")
    def hh_settings():
        profs = []
        for p in Q("select id, name from profiles order by id"):
            lim = max_age(p["id"])
            d = dict(id=p["id"], name=p["name"], max_age=lim, allowed=0, unknown=0)
            if lim:
                d["allowed"] = Q("select count(*) from hh_allow where profile_id=?", p["id"])[0][0]
                d["unknown"] = Q("select count(*) " + UNKNOWN_SQL, p["id"], p["id"], p["id"])[0][0]
            profs.append(d)
        cnt = Q("select count(*) n, sum(case when age is not null then 1 else 0 end) k from hh_meta")[0]
        return core.jsonify(tmdb=core.tmdb_enabled(), ages=list(AGES), profiles=profs,
                            cached=cnt["n"] or 0, rated=cnt["k"] or 0)

    @app.post("/api/household/age")
    def hh_age():
        d = core.request.get_json(force=True)
        pid, age = int(d.get("profile_id", 0)), int(d.get("age", 0))
        if not Q("select 1 from profiles where id=?", pid) or not 0 <= age <= 18:
            core.abort(400)
        X("insert or replace into hh_prof(profile_id,max_age) values(?,?)", pid, age)
        return core.jsonify(ok=True)

    @app.get("/api/household/review")
    def hh_review():
        a = core.request.args
        pid = int(a.get("profile", 0))
        lim = min(int(a.get("limit", 60)), 200)
        rows = Q("select i.id, i.kind, i.ext_id, i.name, i.year, i.cat_name, i.tmdb_id " + UNKNOWN_SQL +
                 " order by max(i.new_date,i.upd_date) desc limit ?", pid, pid, pid, lim)
        return core.jsonify(items=[dict(id=r["id"], kind=r["kind"], ext_id=r["ext_id"], name=r["name"], year=r["year"],
                                        cat=r["cat_name"], reason="geen TMDB-koppeling" if not r["tmdb_id"] else "geen leeftijd bekend")
                                   for r in rows])

    @app.post("/api/household/allow")
    def hh_allow():
        d = core.request.get_json(force=True)
        pid, kind, ext = int(d.get("profile_id", 0)), d.get("kind"), str(d.get("ext_id", ""))
        if kind not in ("vod", "series") or not ext or not Q("select 1 from profiles where id=?", pid):
            core.abort(400)
        if d.get("allow", True):
            X("insert or ignore into hh_allow values(?,?,?)", pid, kind, ext)
        else:
            X("delete from hh_allow where profile_id=? and kind=? and ext_id=?", pid, kind, ext)
        _cache.clear()
        return core.jsonify(ok=True)

    # ---------- smaakprofiel + aanbevelingen ----------
    _cache = {}

    def cached(key, fn, ttl=120):
        v = _cache.get(key)
        if v and time.time() - v[0] < ttl:
            return v[1]
        rows = fn()
        _cache[key] = (time.time(), rows)
        return rows

    def taste(pid):
        rows = Q("select s.status st, s.ts ts, i.kind k, i.cat_id cid, i.lang lg, i.year yr, m.genres gn "
                 "from state s join items i on i.kind=s.kind and i.ext_id=s.ext_id "
                 "left join hh_meta m on m.kind=i.kind and m.tmdb_id=i.tmdb_id "
                 "where s.profile_id=? and s.kind in ('vod','series') and s.status in ('seen','want','bezig','ignore')", pid)
        now = time.time()
        gen, cat, lang = Counter(), Counter(), Counter()
        years, npos = [], 0
        for r in rows:
            w = {"seen": 1.0, "bezig": 1.2, "want": 1.5, "ignore": -0.7}[r["st"]]
            w *= 0.5 + 0.5 * max(0.0, 1 - (now - (r["ts"] or now)) / (365 * DAY))
            if w > 0:
                npos += 1
                if (r["yr"] or "").isdigit():
                    years.append((int(r["yr"]), w))
            for g in (r["gn"] or "").strip("|").split("|"):
                if g:
                    gen[g] += w
            cat[(r["k"], r["cid"])] += w
            if r["lg"]:
                lang[r["lg"]] += w
        sw = sum(w for _, w in years)
        return dict(n=npos, gen=gen, cat=cat, lang=lang, year=(sum(y * w for y, w in years) / sw) if sw else None)

    def norm_aff(c):
        top = max((v for v in c.values()), default=0)
        return {k: max(-0.5, v / top) for k, v in c.items()} if top > 0 else {}

    def recommend(pid, kind):
        t = taste(pid)
        if t["n"] == 0:
            return []
        gaff, caff, laff = norm_aff(t["gen"]), norm_aff(t["cat"]), norm_aff(t["lang"])
        pool = {}
        for order in ("rating", "new"):
            for r in core.fetch_items(pid, kind, status="unseen", order=order, limit=1200):
                pool[r["id"]] = r
        rows = core.dedupe(list(pool.values()))
        meta = {r["tmdb_id"]: r["genres"] for r in Q("select tmdb_id, genres from hh_meta where kind=? and ok=1", kind)}
        use_g = bool(gaff)
        scored = []
        for r in rows:
            gl = [g for g in (meta.get(r["tmdb_id"], "") or "").strip("|").split("|") if g]
            ga = [gaff.get(g, 0.0) for g in gl]
            g = (sum(sorted(ga, reverse=True)[:3]) / min(3, len(ga))) if (use_g and ga) else None
            c = caff.get((kind, r["cat_id"]), 0.0)
            lg = laff.get(r["lang"] or "", 0.0)
            y = 0.5
            if t["year"] and (r["year"] or "").isdigit():
                y = max(0.0, 1 - abs(int(r["year"]) - t["year"]) / 25)
            rt = (r["rating"] or 5.0) / 10
            if g is not None:
                s = 0.40 * g + 0.25 * c + 0.15 * lg + 0.05 * y + 0.15 * rt
            else:
                s = 0.45 * c + 0.30 * lg + 0.05 * y + 0.20 * rt
            grp = max(gl, key=lambda x: gaff.get(x, 0)) if (gl and use_g) else r["cat_id"]
            scored.append([s, r, grp])
        # variatie: elke herhaling van dezelfde hoofdgroep kost een beetje score
        out, used = [], Counter()
        scored.sort(key=lambda x: -x[0])
        cand = scored[:600]
        while cand and len(out) < 100:
            best = max(range(len(cand)), key=lambda i: cand[i][0] - 0.06 * used[cand[i][2]])
            s, r, grp = cand.pop(best)
            used[grp] += 1
            out.append(r)
        return out

    def virt_recs(pid, kind):
        try:
            return cached(("rec", pid, kind), lambda: recommend(pid, kind))
        except Exception:  # noqa: BLE001
            return []

    def popular(pid, kind):
        cut = int(time.time()) - 30 * DAY
        rank = {r["ext_id"]: (r["c"], r["t"]) for r in Q(
            "select ext_id, count(distinct profile_id) c, max(ts) t from state where profile_id<>? and kind=? "
            "and status in ('seen','want','bezig') and ts>? group by ext_id", pid, kind, cut)}
        if not rank:
            return []
        rows = core.fetch_items(pid, kind, status="unseen", limit=None,
                                extra="exists(select 1 from state o where o.profile_id<>? and o.kind=i.kind and "
                                      "o.ext_id=i.ext_id and o.status in ('seen','want','bezig') and o.ts>?)",
                                extra_args=(pid, cut))
        rows = sorted(core.dedupe(rows), key=lambda r: rank.get(r["ext_id"], (0, 0)), reverse=True)
        return rows[:100]

    def virt_pop(pid, kind):
        try:
            return cached(("pop", pid, kind), lambda: popular(pid, kind))
        except Exception:  # noqa: BLE001
            return []

    core.EXT["virt"].append((6, "★ Voor jou", ("vod", "series"), virt_recs))
    core.EXT["virt"].append((8, "★ Populair in huis", ("vod", "series"), virt_pop))

    # ---------- statistieken ----------
    @app.get("/api/household/stats")
    def hh_stats():
        now = int(time.time())
        months = []
        y, m = time.localtime(now).tm_year, time.localtime(now).tm_mon
        for _ in range(12):
            months.append(f"{y:04d}-{m:02d}")
            m -= 1
            if m == 0:
                y, m = y - 1, 12
        months.reverse()
        profiles = []
        for p in Q("select id, name from profiles order by id"):
            pid = p["id"]
            ev = {}
            for r in Q("select kind, ext_id, ts from state where profile_id=? and status='seen' and kind in ('vod','ep')", pid):
                ev[(r["kind"], r["ext_id"])] = [r["ts"]]
            pl = defaultdict(list)
            for r in Q("select kind, ext_id, ts from plays where profile_id=?", pid):
                pl[(r["kind"], r["ext_id"])].append(r["ts"])
            ev.update(pl)  # plays (met herhalingen) gaan voor op de gezien-markering van hetzelfde item
            per = Counter(time.strftime("%Y-%m", time.localtime(t)) for v in ev.values() for t in v if t)
            used = Q("select i.kind k, i.cat_id cid, i.cat_name cn, i.lang lg, m.genres gn from state s "
                     "join items i on i.kind=s.kind and i.ext_id=s.ext_id left join hh_meta m on m.kind=i.kind "
                     "and m.tmdb_id=i.tmdb_id where s.profile_id=? and s.kind in ('vod','series') "
                     "and s.status in ('seen','bezig','want')", pid)
            gen, lang, cats = Counter(), Counter(), Counter()
            for r in used:
                for g in (r["gn"] or "").strip("|").split("|"):
                    if g:
                        gen[g] += 1
                if r["lg"]:
                    lang[r["lg"]] += 1
                cats[(r["k"], r["cn"])] += 1
            usedkeys = {(r["k"], r["cid"]) for r in used}
            hidden = {(r["kind"], r["cat_id"]) for r in Q("select kind, cat_id from hidden where profile_id=?", pid)}
            unused = [dict(name=r["cn"], kind=r["kind"], n=r["n"]) for r in Q(
                "select kind, cat_id, max(cat_name) cn, count(*) n from items where removed_at is null and "
                "provider_id in (select id from providers where enabled=1) group by kind, cat_id order by n desc")
                if (r["kind"], r["cat_id"]) not in usedkeys and (r["kind"], r["cat_id"]) not in hidden][:15]
            profiles.append(dict(
                id=pid, name=p["name"], total=sum(per.values()),
                months=[dict(m=k, n=per.get(k, 0)) for k in months],
                genres=[dict(name=k, n=v) for k, v in gen.most_common(8)],
                langs=[dict(name=k, n=v) for k, v in lang.most_common(6)],
                cats=[dict(name=k[1], kind=k[0], n=v) for k, v in cats.most_common(8)],
                unused=unused))
        growth = []
        for pv in Q("select id, name from providers order by id"):
            last, pts, cur = {}, [], None
            for r in Q("select kind, total, started from runs where provider_id=? and ok=1 and total is not null "
                       "order by started", pv["id"]):
                last[r["kind"]] = r["total"]
                day = time.strftime("%Y-%m-%d", time.localtime(r["started"]))
                pt = dict(d=day, t=r["started"], vod=last.get("vod", 0), series=last.get("series", 0))
                if cur and cur["d"] == day:
                    pts[-1] = pt
                else:
                    pts.append(pt)
                cur = pt
            growth.append(dict(id=pv["id"], name=pv["name"], points=pts))
        return core.jsonify(profiles=profiles, growth=growth, genres_known=bool(Q("select 1 from hh_meta where ok=1 limit 1")))
