"""Kijkers: wie heeft wat gekeken (met duim omhoog/omlaag) en aanbevelingen op basis daarvan.

Kijkers staan los van profielen: een profiel is een playlist in de tv-app, een kijker is een persoon of groepje
(zelf in te richten op de pagina Aanbevelingen). Een titel wordt herkend over alle versies (taal/kwaliteit) heen.

Tabellen: vw_viewer(id, name), vw_title(id, kind, tkey, tmdb_id, ext_id, name, year),
vw_watch(title_id, viewer_id, verdict, ts), vw_rec(kind, tmdb_id, js, fetched).
"""
import json
import time

DAY = 86400
LANGS = ("NL", "MULTI", "EN", "BE", "OVERIG")  # voorkeursvolgorde; andere talen worden niet aanbevolen
WEIGHT = {1: 1.0, 0: 0.35, -1: -0.8}           # duim omhoog, alleen gekeken, duim omlaag


def register(core):
    Q, X, app, jsonify, request = core.Q, core.X, core.app, core.jsonify, core.request
    con = core.db()
    con.executescript("""
    create table if not exists vw_viewer(id integer primary key, name text);
    create table if not exists vw_title(id integer primary key, kind text, tkey text, tmdb_id integer, ext_id text,
      name text, year text, unique(kind, tkey));
    create table if not exists vw_watch(title_id integer, viewer_id integer, verdict integer default 0, ts integer,
      primary key(title_id, viewer_id));
    create table if not exists vw_rec(kind text, tmdb_id integer, js text, fetched integer, primary key(kind, tmdb_id));
    """)
    try:
        con.execute("alter table vw_viewer add column enabled integer default 1")
    except Exception:  # noqa: BLE001  (bestaat al)
        pass
    try:
        con.execute("alter table vw_viewer add column max_age integer default 0")
    except Exception:  # noqa: BLE001  (bestaat al)
        pass
    con.commit()
    con.close()

    # ---------- titels herkennen ----------
    def ident(name, year):
        title = core.tmdb_title(name)
        y = str(year or "") or core.year_from_name(name)
        return title, y, f"{core.norm(title)}|{y}"

    def find_title(row):
        _, _, key = ident(row["name"], row["year"])
        r = Q("select * from vw_title where kind=? and (tkey=? or (tmdb_id is not null and tmdb_id=?))",
              row["kind"], key, row["tmdb_id"] or -1)
        return r[0] if r else None

    def tmdb_lookup(kind, title, year):
        if not core.tmdb_enabled() or not core.norm(title):
            return None
        path = "/search/movie" if kind == "vod" else "/search/tv"
        extra = {("year" if kind == "vod" else "first_air_date_year"): year} if year else {}
        try:
            res = core.tmdb(path, query=title, include_adult="false", **extra).get("results", [])
            if not res and extra:
                res = core.tmdb(path, query=title, include_adult="false").get("results", [])
        except Exception:  # noqa: BLE001  (later opnieuw)
            return None
        nt = core.norm(title)
        c = [x for x in res if nt in (core.norm(x.get("title") or x.get("name") or ""),
                                      core.norm(x.get("original_title") or x.get("original_name") or ""))]
        return max(c, key=lambda x: x.get("popularity", 0))["id"] if c else None

    def viewers(all_=False):
        return Q("select v.id, v.name, v.enabled, v.max_age, count(w.title_id) n from vw_viewer v left join vw_watch w "
                 f"on w.viewer_id=v.id {'' if all_ else 'where v.enabled=1'} group by v.id order by v.id")

    def jitem(row):
        vs = viewers()
        t = find_title(row)
        marks = {r["viewer_id"]: r["verdict"] for r in Q("select viewer_id, verdict from vw_watch where title_id=?",
                                                        t["id"])} if t else {}
        return dict(vw=[dict(id=v["id"], name=v["name"], watched=v["id"] in marks, verdict=marks.get(v["id"], 0))
                        for v in vs])

    core.EXT["jitem"].append(jitem)

    # ---------- kijkers beheren ----------
    def clean_name(vid=0):
        name = str((request.get_json(force=True) or {}).get("name") or "").strip()[:30]
        if not name:
            core.abort(400)
        if any(v["name"].lower() == name.lower() and v["id"] != vid for v in viewers(True)):
            return None
        return name

    @app.get("/api/viewers")
    def vw_list():
        return jsonify(viewers=[dict(id=v["id"], name=v["name"], n=v["n"], enabled=bool(v["enabled"]), max_age=v["max_age"] or 0)
                                for v in viewers(True)])

    @app.post("/api/viewers")
    def vw_add():
        name = clean_name()
        if not name:
            return jsonify(ok=False, error="Die naam bestaat al."), 400
        X("insert into vw_viewer(name) values(?)", name)
        return jsonify(ok=True)

    @app.post("/api/viewers/<int:vid>")
    def vw_rename(vid):
        d = request.get_json(force=True) or {}
        if "name" in d:
            name = clean_name(vid)
            if not name:
                return jsonify(ok=False, error="Die naam bestaat al."), 400
            X("update vw_viewer set name=? where id=?", name, vid)
        if "enabled" in d:
            X("update vw_viewer set enabled=? where id=?", 1 if d["enabled"] else 0, vid)
        if "max_age" in d:
            X("update vw_viewer set max_age=? where id=?", max(0, min(18, int(d["max_age"] or 0))), vid)
        return jsonify(ok=True)

    @app.delete("/api/viewers/<int:vid>")
    def vw_del(vid):
        X("delete from vw_watch where viewer_id=?", vid)
        X("delete from vw_viewer where id=?", vid)
        X("delete from vw_title where id not in (select title_id from vw_watch)")
        return jsonify(ok=True)

    # ---------- gekeken + duim ----------
    def mark_seen(p, kind, ext):
        cur = Q("select status from state where profile_id=? and kind=? and ext_id=?", p["id"], kind, ext)
        if cur and cur[0]["status"] == "seen":
            return
        with app.test_request_context("/api/state", method="POST", headers={"X-Profile": p["slug"]},
                                      json=dict(kind=kind, ext_id=ext, status="seen")):
            core.g.auth_profile = p
            core.api_state()

    @app.post("/api/viewers/watch")
    def vw_watch():
        d = request.get_json(force=True)
        item = Q("select * from items where id=?", int(d.get("item_id") or 0))
        vid = int(d.get("viewer_id") or 0)
        if not item or not Q("select 1 from vw_viewer where id=?", vid):
            core.abort(400)
        row = item[0]
        t = find_title(row)
        if not d.get("watched", True):
            if t:
                X("delete from vw_watch where title_id=? and viewer_id=?", t["id"], vid)
                X("delete from vw_title where id=? and id not in (select title_id from vw_watch)", t["id"])
            return jsonify(ok=True)
        verdict = max(-1, min(1, int(d.get("verdict") or 0)))
        if t:
            tid = t["id"]
        else:
            title, year, key = ident(row["name"], row["year"])
            tmdb_id = row["tmdb_id"] or tmdb_lookup(row["kind"], title, year)
            tid = X("insert into vw_title(kind,tkey,tmdb_id,ext_id,name,year) values(?,?,?,?,?,?)",
                    row["kind"], key, tmdb_id, row["ext_id"], title, year).lastrowid
        X("insert or replace into vw_watch values(?,?,?,?)", tid, vid, verdict, int(time.time()))
        if row["kind"] == "vod":  # series niet: die kun je half gezien hebben
            mark_seen(core.cur_profile(), "vod", row["ext_id"])
        return jsonify(ok=True)

    @app.get("/api/viewers/history")
    def vw_history():
        names = {v["id"]: v["name"] for v in viewers()}
        out = {}
        for r in Q("select t.id tid, t.kind, t.ext_id, t.name, t.year, w.viewer_id, w.verdict, w.ts from vw_watch w "
                   "join vw_title t on t.id=w.title_id order by w.ts desc"):
            if r["viewer_id"] not in names:  # uitgeschakelde kijker
                continue
            e = out.get(r["tid"])
            if not e:
                it = Q("select id from items where kind=? and ext_id=? limit 1", r["kind"], r["ext_id"])
                e = out[r["tid"]] = dict(id=it[0]["id"] if it else 0, kind=r["kind"], name=r["name"], year=r["year"], who=[])
            e["who"].append(dict(id=r["viewer_id"], name=names.get(r["viewer_id"], "?"), verdict=r["verdict"]))
        return jsonify(items=list(out.values())[:300])

    # ---------- aanbevelingen ----------
    def tmdb_recs(kind, tid, budget):
        row = Q("select js, fetched from vw_rec where kind=? and tmdb_id=?", kind, tid)
        if row and row[0]["fetched"] > time.time() - 14 * DAY:
            return json.loads(row[0]["js"]), 0
        old = json.loads(row[0]["js"]) if row else None
        if budget <= 0:
            return old, 0
        out = []
        try:
            for what, factor in (("recommendations", 1.0), ("similar", 0.35)):
                res = core.tmdb(f"/{'movie' if kind == 'vod' else 'tv'}/{tid}/{what}").get("results", [])
                for i, x in enumerate(res[:20]):
                    names = {x.get("title") or x.get("name"), x.get("original_title") or x.get("original_name")}
                    out.append(dict(id=x["id"], t=[n for n in names if n], f=factor * (1.5 - i / 40),
                                    y=(x.get("release_date") or x.get("first_air_date") or "")[:4]))
        except Exception:  # noqa: BLE001
            return old, 1
        X("insert or replace into vw_rec values(?,?,?,?)", kind, tid, json.dumps(out), int(time.time()))
        return out, 1

    _index = {}

    def name_index():
        """(soort, genormaliseerde titel, jaar) -> item-id's; vangnet voor titels zonder TMDB-koppeling."""
        if _index and time.time() - _index["t"] < 1800:
            return _index["d"]
        d = {}
        for r in Q("select id, kind, name, year from items where removed_at is null and provider_id in "
                   "(select id from providers where enabled=1)"):
            title, y, _ = ident(r["name"], r["year"])
            d.setdefault((r["kind"], core.norm(title), y), []).append(r["id"])
        _index.update(t=time.time(), d=d)
        return d

    def catalog_rows(pid, kind, cand):
        idx = name_index()
        ids = []
        for c in cand:
            y = int(c["y"]) if c["y"].isdigit() else 0
            years = [c["y"], str(y - 1), str(y + 1)] if y else [""]
            if kind == "series":
                years.append("")
            for name in c["t"]:
                for yr in years:
                    ids += idx.get((kind, core.norm(name), yr), [])
        tids = [c["id"] for c in cand]
        rows = []
        for i in range(0, max(len(ids), len(tids)), 400):
            a, b = ids[i:i + 400], tids[i:i + 400]
            parts = ([f"i.id in ({','.join('?' * len(a))})"] if a else []) + \
                    ([f"i.tmdb_id in ({','.join('?' * len(b))})"] if b else [])
            rows += core.fetch_items(pid, kind, extra="(" + " or ".join(parts) + ")", extra_args=a + b, limit=None)
        return rows

    @app.get("/api/viewers/recs")
    def vw_recs():
        if not core.tmdb_enabled():
            return jsonify(tmdb=False, items=[], seeds=0, pending=0)
        pid = core.cur_profile()["id"]
        on = [v["id"] for v in viewers()]
        sel = [i for i in (int(x) for x in request.args.get("v", "").split(",") if x.isdigit()) if i in on] or on
        if not sel:
            return jsonify(tmdb=True, items=[], seeds=0, pending=0)
        ph = ",".join("?" * len(sel))
        watched = {}
        for r in Q(f"select t.*, w.verdict, w.ts from vw_watch w join vw_title t on t.id=w.title_id "
                   f"where w.viewer_id in ({ph}) order by w.ts desc", *sel):
            s = watched.setdefault(r["id"], dict(row=r, weight=0.0))
            s["weight"] += WEIGHT[r["verdict"]]
        seeds = sorted(watched.values(), key=lambda s: -abs(s["weight"]))[:60]
        score, budget, pending = {}, 12, 0
        for s in seeds:
            r = s["row"]
            tid = r["tmdb_id"]
            if not tid:
                tid = tmdb_lookup(r["kind"], r["name"], r["year"])
                if not tid:
                    continue
                X("update vw_title set tmdb_id=? where id=?", tid, r["id"])
            recs, used = tmdb_recs(r["kind"], tid, budget)
            budget -= used
            if recs is None:
                pending += 1
                continue
            for c in recs:
                e = score.setdefault((r["kind"], c["id"]), dict(c=c, s=0.0, why=None, best=0.0))
                pts = s["weight"] * c["f"]
                e["s"] += pts
                if pts > e["best"]:
                    e["best"], e["why"] = pts, (r["name"], r["verdict"])
        done_tmdb = {(s["row"]["kind"], s["row"]["tmdb_id"]) for s in watched.values() if s["row"]["tmdb_id"]}
        done_key = {(s["row"]["kind"], s["row"]["tkey"]) for s in watched.values()}
        out = []
        for kind in core.KINDS:
            cands = sorted((e for (k, t), e in score.items() if k == kind and e["s"] > 0 and (k, t) not in done_tmdb),
                           key=lambda e: -e["s"])[:250]
            if not cands:
                continue
            by_tmdb = {e["c"]["id"]: e for e in cands}
            by_name = {core.norm(n): e for e in reversed(cands) for n in e["c"]["t"]}
            best, blocked = {}, set()
            for r in catalog_rows(pid, kind, [e["c"] for e in cands]):
                title, _, key = ident(r["name"], r["year"])
                e = by_tmdb.get(r["tmdb_id"]) or by_name.get(core.norm(title))
                if not e:
                    continue
                k = e["c"]["id"]
                if r["status"] in ("seen", "ignore") or (kind, key) in done_key:
                    blocked.add(k)  # ook de andere versies van deze titel niet aanbevelen
                    continue
                lang = r["lang"] or "OVERIG"
                if lang in LANGS and (k not in best or LANGS.index(lang) < best[k][0]):
                    best[k] = (LANGS.index(lang), r, e)
            for k, (_, r, e) in best.items():
                if k in blocked:
                    continue
                j = core.jitem(r)
                j["score"] = round(e["s"], 3)
                j["why"] = dict(name=e["why"][0], liked=e["why"][1] == 1) if e["why"] else None
                out.append(j)
        limits = [v["max_age"] for v in viewers() if v["id"] in sel and v["max_age"]]
        if limits:  # zit er een kind bij, dan alleen titels met een bekende leeftijd tot die grens
            lim = min(limits)
            ok = {r["id"] for r in Q("select i.id from items i join hh_meta m on m.kind=i.kind and m.tmdb_id=i.tmdb_id "
                                     "where m.age is not null and m.age<=?", lim)}
            out = [j for j in out if j["id"] in ok]
        out.sort(key=lambda x: (-x["score"], -(x["rating"] or 0)))
        return jsonify(tmdb=True, items=out[:90], seeds=len(watched), pending=pending)
