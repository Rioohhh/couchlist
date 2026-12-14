"""Extra's voor de app: verder kijken, agenda, aanbevelingen, statistieken, verdwenen titels, bulkacties,
eigen beoordeling en export/import van lijsten.

Tabellen: ratings(profile_id, kind, ext_id, stars, ts), extras_rec(kind, tmdb_id, js, fetched).
"""
import json
import time

DAY = 86400


def register(core):
    Q, X, app, jsonify, request = core.Q, core.X, core.app, core.jsonify, core.request
    con = core.db()
    con.executescript("""
    create table if not exists ratings(profile_id integer, kind text, ext_id text, stars integer, ts integer,
      primary key(profile_id, kind, ext_id));
    create table if not exists extras_rec(kind text, tmdb_id integer, js text, fetched integer, primary key(kind, tmdb_id));
    """)
    con.commit()
    con.close()

    def chunks(seq, n=400):
        seq = list(seq)
        for i in range(0, len(seq), n):
            yield seq[i:i + n]

    def items_by_ext(pid, kind, exts):
        out = []
        for part in chunks(exts):
            ph = ",".join("?" * len(part))
            out += core.fetch_items(pid, kind, status="all_", extra=f"i.ext_id in ({ph})", extra_args=part, limit=None) \
                if False else core.fetch_items(pid, kind, extra=f"i.ext_id in ({ph})", extra_args=part, limit=None)
        return core.dedupe(out)

    # ---------- verder kijken ----------
    @app.get("/api/continue")
    def api_continue():
        p = core.cur_profile()
        pid = p["id"]
        seen_eps = {r["ext_id"] for r in Q("select ext_id from state where profile_id=? and kind='ep' and status='seen'", pid)}
        last = {}
        for r in Q("select e.series_ext, max(s.ts) ts from state s join eps e on e.ep_id=s.ext_id "
                   "where s.profile_id=? and s.kind='ep' and s.status='seen' group by e.series_ext", pid):
            last[r["series_ext"]] = r["ts"] or 0
        for r in Q("select ext_id, ts from state where profile_id=? and kind='series' and status='bezig' "
                   "union select x.ext_id, 0 from state_extra x where x.profile_id=? and x.kind='series' and x.status='bezig'", pid, pid):
            last.setdefault(r["ext_id"], r["ts"] or 0)
        out = []
        if last:
            rows = items_by_ext(pid, "series", list(last))
            for r in rows:
                if r["status"] in ("seen", "ignore"):
                    continue
                eps = Q("select ep_id, season, num, title from eps where series_ext=? order by season, num", r["ext_id"])
                total = len(eps)
                done = sum(1 for e in eps if e["ep_id"] in seen_eps)
                nxt = next((e for e in eps if e["ep_id"] not in seen_eps), None)
                if total and nxt is None:
                    continue  # alles gezien
                j = core.jitem(r)
                j["next"] = dict(ep_id=nxt["ep_id"], season=nxt["season"], num=nxt["num"], title=nxt["title"] or "") if nxt else None
                j["progress"] = dict(done=done, total=total)
                j["last"] = last.get(r["ext_id"], 0)
                out.append(j)
        out.sort(key=lambda x: -(x["last"] or 0))
        movies = [core.jitem(r) for r in core.dedupe(core.fetch_items(pid, "vod", status="bezig", limit=None, order="new"))[:40]]
        return jsonify(series=out, movies=movies)

    # ---------- agenda ----------
    @app.get("/api/agenda")
    def api_agenda():
        p = core.cur_profile()
        pid = p["id"]
        today = time.strftime("%Y-%m-%d")
        horizon = time.strftime("%Y-%m-%d", time.gmtime(time.time() + 120 * DAY))
        back = time.strftime("%Y-%m-%d", time.gmtime(time.time() - 21 * DAY))
        try:
            tv = {r["tmdb_id"]: r for r in Q("select tmdb_id, name, status, next_air, last_air from seriesplus_tv")}
        except Exception:  # noqa: BLE001  (seriescontrole niet geladen)
            return jsonify(upcoming=[], recent=[], tmdb=core.tmdb_enabled())
        follow = [r["ext_id"] for r in Q(
            "select ext_id from state where profile_id=? and kind='series' and status in ('want','bezig') "
            "union select ext_id from state_extra where profile_id=? and kind='series' and status in ('want','bezig')", pid, pid)]
        up, rec = [], []
        for r in items_by_ext(pid, "series", follow):
            t = tv.get(r["tmdb_id"]) if r["tmdb_id"] else None
            if not t:
                continue
            j = core.jitem(r)
            na, la = t["next_air"] or "", t["last_air"] or ""
            if na and today <= na <= horizon:
                up.append(dict(item=j, date=na, tmdb_status=t["status"] or ""))
            elif la and back <= la <= today:
                rec.append(dict(item=j, date=la, tmdb_status=t["status"] or ""))
        up.sort(key=lambda x: x["date"])
        rec.sort(key=lambda x: x["date"], reverse=True)
        return jsonify(upcoming=up, recent=rec, tmdb=core.tmdb_enabled(), followed=len(follow))

    # ---------- aanbevelingen ----------
    def recs_for(kind, tid, budget):
        row = Q("select js, fetched from extras_rec where kind=? and tmdb_id=?", kind, tid)
        if row and row[0]["fetched"] > time.time() - 14 * DAY:
            return json.loads(row[0]["js"]), 0
        if budget <= 0:
            return (json.loads(row[0]["js"]) if row else None), 0
        try:
            res = core.tmdb(f"/{'movie' if kind == 'vod' else 'tv'}/{tid}/recommendations")
            ids = [x["id"] for x in res.get("results", [])[:20]]
        except Exception:  # noqa: BLE001
            return (json.loads(row[0]["js"]) if row else None), 1
        X("insert or replace into extras_rec values(?,?,?,?)", kind, tid, json.dumps(ids), int(time.time()))
        time.sleep(0.1)
        return ids, 1

    @app.get("/api/recommend")
    def api_recommend():
        p = core.cur_profile()
        pid = p["id"]
        if not core.tmdb_enabled():
            return jsonify(items=[], tmdb=False)
        seeds = Q("select s.kind, s.ext_id from state s where s.profile_id=? and s.kind in ('vod','series') "
                  "and s.status in ('seen','want') order by s.ts desc limit 30", pid)
        score, pending = {}, 0
        budget = 10
        for s in seeds:
            r = Q("select tmdb_id from items where kind=? and ext_id=? and tmdb_id is not null limit 1", s["kind"], s["ext_id"])
            if not r:
                continue
            ids, used = recs_for(s["kind"], r[0]["tmdb_id"], budget)
            budget -= used
            if ids is None:
                pending += 1
                continue
            for i, tid in enumerate(ids):
                score[(s["kind"], tid)] = score.get((s["kind"], tid), 0) + 1 + (0.3 if i < 5 else 0)
        out = []
        for kind in core.KINDS:
            cand = {tid: sc for (k, tid), sc in score.items() if k == kind}
            for part in chunks(cand):
                ph = ",".join("?" * len(part))
                rows = core.fetch_items(pid, kind, extra=f"i.tmdb_id in ({ph}) and s.status is null", extra_args=part, limit=None)
                for r in core.dedupe(rows):
                    j = core.jitem(r)
                    j["score"] = cand.get(r["tmdb_id"], 0)
                    out.append(j)
        out.sort(key=lambda x: (-x["score"], -(x["rating"] or 0)))
        return jsonify(items=out[:120], tmdb=True, pending=pending, seeds=len(seeds))

    # ---------- statistieken ----------
    @app.get("/api/stats")
    def api_stats():
        p = core.cur_profile()
        pid = p["id"]
        try:  # versies van dezelfde titel tellen één keer
            counted = Q("select s.kind, s.status, count(distinct coalesce(v.group_key, s.ext_id)) n from state s "
                        "left join items i on i.kind=s.kind and i.ext_id=s.ext_id left join versions_item v on v.item_id=i.id "
                        "where s.profile_id=? group by s.kind, s.status", pid)
        except Exception:  # noqa: BLE001  (versiemodule niet geladen)
            counted = Q("select kind, status, count(*) n from state where profile_id=? group by kind, status", pid)
        by = {f"{r['kind']}:{r['status']}": r["n"] for r in counted}
        for r in Q("select kind, status, count(*) n from state_extra where profile_id=? group by kind, status", pid):
            by[f"{r['kind']}:{r['status']}"] = by.get(f"{r['kind']}:{r['status']}", 0) + r["n"]
        months = {}
        since = int(time.time()) - 400 * DAY
        try:  # zelfde telling als de cijfers erboven: versies van dezelfde titel tellen een keer
            per_month = Q("select s.kind, strftime('%Y-%m', s.ts, 'unixepoch') m, count(distinct coalesce(v.group_key, s.ext_id)) n "
                          "from state s left join items i on i.kind=s.kind and i.ext_id=s.ext_id left join versions_item v on v.item_id=i.id "
                          "where s.profile_id=? and s.status='seen' and s.ts>? group by s.kind, m", pid, since)
        except Exception:  # noqa: BLE001  (versiemodule niet geladen)
            per_month = Q("select kind, strftime('%Y-%m', ts, 'unixepoch') m, count(*) n from state "
                          "where profile_id=? and status='seen' and ts>? group by kind, m", pid, since)
        for r in per_month:
            months.setdefault(r["m"], {"vod": 0, "series": 0, "ep": 0})[r["kind"]] = r["n"]
        top = Q("select i.cat_name, count(*) n from state s join items i on i.kind=s.kind and i.ext_id=s.ext_id "
                "where s.profile_id=? and s.status='seen' and s.kind in ('vod','series') group by i.cat_name "
                "order by n desc limit 40", pid)
        cats = {}
        for r in top:
            nm = core.clean(r["cat_name"] or "")
            cats[nm] = cats.get(nm, 0) + r["n"]
        topc = sorted(cats.items(), key=lambda kv: -kv[1])[:8]
        done = 0
        for r in Q("select s.ext_id from state s where s.profile_id=? and s.kind='series' and s.status='seen'", pid):
            done += 1
        return jsonify(counts=by, months=[dict(month=m, **v) for m, v in sorted(months.items())], top_cats=topc,
                       series_done=done, ratings=Q("select count(*) from ratings where profile_id=?", pid)[0][0])

    # ---------- verdwenen titels ----------
    @app.get("/api/gone")
    def api_gone():
        p = core.cur_profile()
        pid = p["id"]
        out = []
        rows = Q("select i.id, i.kind, i.ext_id, i.name, i.year, i.removed_at, coalesce(s.status,'') st, i.tmdb_id "
                 "from items i join state s on s.profile_id=? and s.kind=i.kind and s.ext_id=i.ext_id "
                 "where i.removed_at is not null and s.status in ('want','bezig') and i.kind in ('vod','series')", pid)
        for r in rows:
            alive = Q("select 1 from items i2 where i2.removed_at is null and i2.kind=? and ((?>0 and i2.tmdb_id=?) or "
                      "(i2.norm=(select norm from items where id=?) and i2.year=?)) limit 1",
                      r["kind"], r["tmdb_id"] or 0, r["tmdb_id"] or 0, r["id"], r["year"] or "")
            if not alive:
                out.append(dict(id=r["id"], kind=r["kind"], name=r["name"], year=r["year"], status=r["st"], removed=r["removed_at"]))
        for r in Q("select i.id, i.kind, i.ext_id, i.name, i.year, i.removed_at, l.name lname from pl_item m "
                   "join pl_list l on l.id=m.list_id join items i on i.kind=m.kind and i.ext_id=m.ext_id "
                   "where l.profile_id=? and i.removed_at is not null", pid):
            if not any(o["id"] == r["id"] for o in out):
                out.append(dict(id=r["id"], kind=r["kind"], name=r["name"], year=r["year"], status="lijst: " + r["lname"],
                                removed=r["removed_at"]))
        out.sort(key=lambda x: -(x["removed"] or 0))
        return jsonify(items=out[:200])

    # ---------- bulkacties ----------
    @app.post("/api/state/bulk")
    def api_state_bulk():
        """{items:[{kind,ext_id}], op:'add'|'remove', status:'want'|'bezig'|'seen'|'ignore'} ; hergebruikt /api/state."""
        p = core.cur_profile()
        d = request.get_json(force=True)
        st, op = d.get("status"), d.get("op", "add")
        if st not in core.PRIO or op not in ("add", "remove"):
            core.abort(400)
        n = 0
        for it in (d.get("items") or [])[:300]:
            kind, ext = it.get("kind"), str(it.get("ext_id"))
            if kind not in ("vod", "series"):
                continue
            cur = Q("select status from state where profile_id=? and kind=? and ext_id=?", p["id"], kind, ext)
            act = {r["status"] for r in Q("select status from state_extra where profile_id=? and kind=? and ext_id=?", p["id"], kind, ext)}
            if cur and cur[0]["status"]:
                act.add(cur[0]["status"])
            if (op == "add") == (st in act):
                continue
            with app.test_request_context("/api/state", method="POST", headers={"X-Profile": p["slug"]},
                                          json=dict(kind=kind, ext_id=ext, toggle=st)):
                core.g.auth_profile = p
                core.api_state()
            n += 1
        return jsonify(ok=True, changed=n)

    # ---------- eigen beoordeling ----------
    @app.get("/api/rate")
    def api_rate_get():
        p = core.cur_profile()
        r = Q("select stars from ratings where profile_id=? and kind=? and ext_id=?", p["id"],
              request.args.get("kind", ""), str(request.args.get("ext_id", "")))
        return jsonify(stars=r[0]["stars"] if r else 0)

    @app.post("/api/rate")
    def api_rate_set():
        p = core.cur_profile()
        d = request.get_json(force=True)
        kind, ext = d.get("kind"), str(d.get("ext_id"))
        try:
            stars = max(0, min(5, int(d.get("stars") or 0)))
        except (ValueError, TypeError):
            stars = 0
        if kind not in ("vod", "series"):
            core.abort(400)
        if stars:
            X("insert or replace into ratings values(?,?,?,?,?)", p["id"], kind, ext, stars, int(time.time()))
        else:
            X("delete from ratings where profile_id=? and kind=? and ext_id=?", p["id"], kind, ext)
        return jsonify(ok=True)

    # ---------- export / import ----------
    @app.get("/api/export")
    def api_export():
        p = core.cur_profile()
        pid = p["id"]
        st = [dict(kind=r["kind"], ext_id=r["ext_id"], status=r["status"], ts=r["ts"]) for r in
              Q("select * from state where profile_id=?", pid)]
        ex = [dict(kind=r["kind"], ext_id=r["ext_id"], status=r["status"]) for r in
              Q("select * from state_extra where profile_id=?", pid)]
        pls = []
        for l in Q("select * from pl_list where profile_id=? order by id", pid):
            pls.append(dict(name=l["name"], smart=json.loads(l["smart"]) if l["smart"] else None,
                            items=[[r["kind"], r["ext_id"]] for r in Q("select kind, ext_id from pl_item where list_id=?", l["id"])]
                            if not l["src"] else []))
        rt = [dict(kind=r["kind"], ext_id=r["ext_id"], stars=r["stars"]) for r in Q("select * from ratings where profile_id=?", pid)]
        names = {}
        for r in Q("select kind, ext_id, name, year from items where (kind, ext_id) in (select kind, ext_id from state where profile_id=?)", pid):
            names[f"{r['kind']}:{r['ext_id']}"] = f"{r['name']} ({r['year']})" if r["year"] else r["name"]
        data = dict(app="couchlist", version=1, exported=int(time.time()), profile=p["name"], state=st, extra=ex,
                    playlists=pls, ratings=rt, names=names)
        resp = core.Response(json.dumps(data, ensure_ascii=False), mimetype="application/json")
        resp.headers["Content-Disposition"] = f"attachment; filename=couchlist-{p['slug']}-{time.strftime('%Y%m%d')}.json"
        return resp

    @app.post("/api/import")
    def api_import():
        p = core.cur_profile()
        pid = p["id"]
        d = request.get_json(force=True, silent=True) or {}
        if d.get("app") not in ("couchlist", "iptv-tracker"):
            return jsonify(ok=False, error="Dit is geen export van Couchlist."), 400
        con = core.db()
        n = 0
        for s in d.get("state", [])[:200000]:
            if s.get("kind") in ("vod", "series", "ep") and s.get("status") in core.PRIO:
                con.execute("insert or ignore into state values(?,?,?,?,?)", (pid, s["kind"], str(s["ext_id"]), s["status"], int(s.get("ts") or time.time())))
                n += 1
        for s in d.get("extra", [])[:200000]:
            if s.get("kind") in ("vod", "series") and s.get("status") in core.PRIO:
                con.execute("insert or ignore into state_extra values(?,?,?,?)", (pid, s["kind"], str(s["ext_id"]), s["status"]))
        for r in d.get("ratings", []):
            if r.get("kind") in ("vod", "series") and 1 <= int(r.get("stars") or 0) <= 5:
                con.execute("insert or ignore into ratings values(?,?,?,?,?)", (pid, r["kind"], str(r["ext_id"]), int(r["stars"]), int(time.time())))
        pl = 0
        have = {r[0].lower() for r in con.execute("select name from pl_list where profile_id=?", (pid,))}
        for l in d.get("playlists", []):
            nm = str(l.get("name") or "")[:40]
            if not nm or nm.lower() in have or len(have) >= 10:
                continue
            lid = con.execute("insert into pl_list(profile_id,name,created,smart) values(?,?,?,?)",
                              (pid, nm, int(time.time()), json.dumps(l["smart"], ensure_ascii=False) if isinstance(l.get("smart"), dict) else None)).lastrowid
            for k, e in l.get("items", []):
                if k in ("vod", "series"):
                    con.execute("insert or ignore into pl_item values(?,?,?)", (lid, k, str(e)))
            have.add(nm.lower())
            pl += 1
        con.commit()
        con.close()
        return jsonify(ok=True, state=n, playlists=pl)
