"""Extra's voor de app: verder kijken, agenda, aanbevelingen, statistieken, verdwenen titels, bulkacties,
eigen beoordeling en export/import van lijsten.

Tabellen: ratings(profile_id, kind, ext_id, stars, ts), extras_rec2(kind, tmdb_id, js, fetched), app_votes(kind, k, votes, avg, ts).
"""
import json
import secrets
import threading
import time

DAY = 86400


def register(core):
    Q, X, app, jsonify, request = core.Q, core.X, core.app, core.jsonify, core.request
    con = core.db()
    con.executescript("""
    create table if not exists ratings(profile_id integer, kind text, ext_id text, stars integer, ts integer,
      primary key(profile_id, kind, ext_id));
    create table if not exists extras_rec2(kind text, tmdb_id integer, js text, fetched integer, primary key(kind, tmdb_id));
    create table if not exists app_votes(kind text, k text, votes integer, avg real, ts integer, primary key(kind, k));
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
        movies = [core.jitem(r) for r in core.dedupe(core.fetch_items(pid, "vod", status="bezig", limit=None, order="new"))
                  if r["status"] not in ("seen", "ignore")][:40]
        return jsonify(series=out, movies=movies)

    # ---------- wissen uit Verder kijken ----------
    # Vergeten, niet negeren: alles wat deze titel daar zet (bezig, gekeken afleveringen, afspeellog, half gekeken)
    # gaat weg en telt niet meer mee. Mijn lijst, playlists en beoordelingen blijven. Later weer kijken mag gewoon.
    undo_buf = {}  # alleen in het geheugen: na een herstart of een volgende wisactie is er niets meer bewaard
    COLS = dict(state=("profile_id", "kind", "ext_id", "status", "ts"), state_extra=("profile_id", "kind", "ext_id", "status"),
                plays=("profile_id", "kind", "ext_id", "ts"), finish_pending=("profile_id", "kind", "ext_id"),
                finish_watched=("profile_id", "kind", "ext_id", "secs", "ts"))

    def versions_of(con, kind, ext):
        try:
            r = con.execute("select v.group_key from items i join versions_item v on v.item_id=i.id "
                            "where i.kind=? and i.ext_id=? limit 1", (kind, ext)).fetchone()
            if r and r[0]:
                return list({ext} | {x[0] for x in con.execute(
                    "select i.ext_id from items i join versions_item v on v.item_id=i.id where v.group_key=? and i.kind=?", (r[0], kind))})
        except Exception:  # noqa: BLE001  (versiemodule niet geladen)
            pass
        return [ext]

    def tables(con):
        return {r[0] for r in con.execute("select name from sqlite_master where type='table'")}

    @app.post("/api/continue/forget")
    def api_forget():
        p = core.cur_profile()
        pid = p["id"]
        d = request.get_json(force=True)
        con = core.db()
        have = tables(con)
        hooks = []
        if d.get("undo"):
            snap = undo_buf.get(pid)
            if not snap or snap["token"] != d["undo"]:
                con.close()
                return jsonify(ok=False, error="Ongedaan maken kan niet meer."), 409
            for kind, ext in snap["titles"]:
                con.execute("delete from state_extra where profile_id=? and kind=? and ext_id=?", (pid, kind, ext))
            for table, rows in snap["rows"].items():
                cols = snap["cols"][table]
                for row in rows:
                    con.execute(f"insert or replace into {table}({','.join(cols)}) values({','.join('?' * len(cols))})", row)
            hooks = snap["hooks"]
            del undo_buf[pid]
            con.commit()
            con.close()
            for kind, ext, _now, before in hooks:
                core._hooks("state", p, kind, ext, before)
            return jsonify(ok=True)

        kind, ext = d.get("kind"), str(d.get("ext_id") or "")
        if kind not in ("vod", "series") or not ext:
            con.close()
            return jsonify(ok=False), 400
        targets = [(kind, x) for x in versions_of(con, kind, ext)]
        if kind == "series":
            targets += [("ep", r[0]) for _k, x in list(targets)
                        for r in con.execute("select ep_id from eps where series_ext=?", (x,))]
        cols = {t: tuple(c[1] for c in con.execute(f"pragma table_info({t})") if c[1] != "id") for t in COLS if t in have}
        snap = dict(token=secrets.token_hex(8), rows={t: [] for t in cols}, cols=cols, titles=[], hooks=[])
        for k, x in targets:
            key = (pid, k, x)
            where = "where profile_id=? and kind=? and ext_id=?"
            for t in cols:
                snap["rows"][t] += [tuple(r) for r in con.execute(f"select {','.join(cols[t])} from {t} {where}", key)]
            act = {r[0] for r in con.execute("select status from state_extra " + where, key)}
            act |= {r[0] for r in con.execute("select status from state " + where, key) if r[0]}
            keep = [] if k == "ep" else [s for s in core.PRIO if s in act and s != "bezig"]
            if act:
                if k != "ep":
                    snap["titles"].append((k, x))
                con.execute("delete from state_extra " + where, key)
                if keep:
                    con.execute("update state set status=? " + where, (keep[0], *key))
                    for s in keep[1:]:
                        con.execute("insert into state_extra values(?,?,?,?)", (*key, s))
                else:
                    con.execute("delete from state " + where, key)
                before = next((s for s in core.PRIO if s in act), None)
                if x == ext or k == "ep":
                    snap["hooks"].append((k, x, keep[0] if keep else None, before))
            for t in ("plays", "finish_pending", "finish_watched"):
                if t in cols:
                    con.execute(f"delete from {t} " + where, key)
            if "trakt_q" in have:  # nog niet verstuurd? dan ook niet meer versturen
                con.execute("delete from trakt_q " + where + " and status in ('new','wait')", key)
        con.commit()
        con.close()
        undo_buf[pid] = snap
        for k, x, now_st, _before in snap["hooks"]:
            core._hooks("state", p, k, x, now_st)
        return jsonify(ok=True, undo=snap["token"])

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
    # Tips uit TMDB, beperkt tot het eigen aanbod. Duimpjes van de kijkers tellen mee, titels met weinig stemmen
    # vallen af en de volgorde wordt gespreid, zodat een marathon van één reeks niet alles bepaalt.
    MIN_VOTES, TIP_VOTES = 50, 25

    def recs_for(kind, tid, budget):
        row = Q("select js, fetched from extras_rec2 where kind=? and tmdb_id=?", kind, tid)
        if row and row[0]["fetched"] > time.time() - 14 * DAY:
            return json.loads(row[0]["js"]), 0
        old = json.loads(row[0]["js"]) if row else None
        if budget <= 0:
            return old, 0
        try:
            res = core.tmdb(f"/{'movie' if kind == 'vod' else 'tv'}/{tid}/recommendations")
            out = [dict(id=x["id"], v=x.get("vote_count") or 0, g=x.get("genre_ids") or []) for x in res.get("results", [])[:20]]
        except Exception:  # noqa: BLE001
            return old, 1
        X("insert or replace into extras_rec2 values(?,?,?,?)", kind, tid, json.dumps(out), int(time.time()))
        time.sleep(0.1)
        return out, 1

    def thumbs():
        """(soort, tmdb_id) -> som van de duimpjes van alle kijkers."""
        try:
            return {(r["kind"], r["tmdb_id"]): r["v"] for r in Q(
                "select t.kind, t.tmdb_id, sum(w.verdict) v from vw_watch w join vw_title t on t.id=w.title_id "
                "join vw_viewer p on p.id=w.viewer_id where p.enabled=1 and t.tmdb_id is not null group by t.kind, t.tmdb_id")}
        except Exception:  # noqa: BLE001  (kijkersmodule niet geladen)
            return {}

    def spread(cands, count):
        """Kies telkens de beste, met een korting voor wat al vaak voorbijkwam (zelfde bron, zelfde genres)."""
        left, out, src_n, gen_n = list(cands), [], {}, {}
        while left and len(out) < count:
            def value(c):
                g = c["g"] or [0]
                return c["s"] / ((1 + 0.6 * src_n.get(c["src"], 0)) * (1 + 0.25 * sum(gen_n.get(x, 0) for x in g) / len(g)))
            best = max(left, key=value)
            left.remove(best)
            out.append(best)
            src_n[best["src"]] = src_n.get(best["src"], 0) + 1
            for x in best["g"] or [0]:
                gen_n[x] = gen_n.get(x, 0) + 1
        return out

    @app.get("/api/recommend")
    def api_recommend():
        p = core.cur_profile()
        pid = p["id"]
        if not core.tmdb_enabled():
            return jsonify(items=[], tmdb=False)
        marks = thumbs()
        seeds = {}  # (soort, tmdb_id) -> gewicht
        for n, s in enumerate(Q("select s.kind, s.ext_id from state s where s.profile_id=? and s.kind in ('vod','series') "
                                "and s.status in ('seen','want') order by s.ts desc limit 60", pid)):
            r = Q("select tmdb_id from items where kind=? and ext_id=? and tmdb_id is not null limit 1", s["kind"], s["ext_id"])
            if r:
                seeds.setdefault((s["kind"], r[0]["tmdb_id"]), 1.0 if n < 20 else 0.6)
        for key, v in marks.items():
            if v:
                seeds[key] = 2.0 * v if v > 0 else -1.0
        score, pending, budget = {}, 0, 15
        for key, weight in sorted(seeds.items(), key=lambda kv: -abs(kv[1])):
            kind, tid = key
            recs, used = recs_for(kind, tid, budget)
            budget -= used
            if recs is None:
                pending += 1
                continue
            for i, c in enumerate(recs):
                e = score.setdefault((kind, c["id"]), dict(parts=[], v=c["v"], g=c["g"]))
                e["parts"].append((weight * (1.3 if i < 5 else 1.0), tid))
        out = []
        for kind in core.KINDS:
            cand = {}
            for (k, tid), e in score.items():
                if k != kind or e["v"] < MIN_VOTES or marks.get((k, tid), 0) < 0:
                    continue
                parts = sorted(e["parts"], key=lambda x: -x[0])
                s = sum(w * 0.5 ** i for i, (w, _) in enumerate(parts))  # tien bronnen uit één reeks tellen niet tienvoudig
                if s > 0:
                    cand[tid] = dict(s=s, g=e["g"], src=parts[0][1], tid=tid)
            rows = {}
            for part in chunks(cand):
                ph = ",".join("?" * len(part))
                for r in core.dedupe(core.fetch_items(pid, kind, extra=f"i.tmdb_id in ({ph}) and s.status is null",
                                                      extra_args=part, limit=None)):
                    rows.setdefault(r["tmdb_id"], r)
            for n, c in enumerate(spread([cand[t] for t in rows], 60)):
                j = core.jitem(rows[c["tid"]])
                j["score"] = round(c["s"], 3)
                out.append((n, -c["s"], j))
        out.sort(key=lambda x: (x[0], x[1]))  # films en series om en om, in de gespreide volgorde
        return jsonify(items=[x[2] for x in out], tmdb=True, pending=pending, seeds=len(seeds))

    # ---------- nieuw en goed beoordeeld ----------
    # Het cijfer van de provider zegt niets over het aantal stemmen (een 10,0 van twee mensen). Daarom eerst bij TMDB
    # navragen; dat gebeurt op de achtergrond en wordt een maand onthouden.
    vote_busy = threading.Lock()

    def vote_key(r):
        return f"{core.norm(core.tmdb_title(r['name']))}|{r['year'] or ''}"

    def fetch_votes(todo):
        try:
            for kind, key, title, year in todo:
                path = "/search/movie" if kind == "vod" else "/search/tv"
                extra = {("year" if kind == "vod" else "first_air_date_year"): year} if year else {}
                res = core.tmdb(path, query=title, include_adult="false", **extra).get("results", [])
                nt = core.norm(title)
                hit = [x for x in res if nt in (core.norm(x.get("title") or x.get("name") or ""),
                                                core.norm(x.get("original_title") or x.get("original_name") or ""))]
                best = max(hit, key=lambda x: x.get("popularity", 0)) if hit else {}
                X("insert or replace into app_votes values(?,?,?,?,?)", kind, key, best.get("vote_count") or 0,
                  best.get("vote_average") or 0, int(time.time()))
                time.sleep(0.12)
        except Exception:  # noqa: BLE001  (limiet of netwerk: volgende keer verder)
            pass
        finally:
            vote_busy.release()

    @app.get("/api/rated")
    def api_rated():
        p = core.cur_profile()
        if not core.tmdb_enabled():
            return jsonify(items=[], tmdb=False, pending=0)
        kind = request.args.get("kind", "all")
        rows = core.dedupe(core.fetch_items(p["id"], kind if kind in core.KINDS else "all", days=30, order="rating",
                                            hide_seen=True, lang=request.args.get("lang") or None, limit=1500,
                                            extra="i.rating>=6.5 and s.status is null and (i.year='' or i.year>=?)",
                                            extra_args=(str(time.localtime().tm_year - 1),)))[:400]
        known = {(r["kind"], r["k"]): r for r in Q("select * from app_votes where ts>?", int(time.time()) - 30 * DAY)}
        good, todo = [], []
        for r in rows:
            key = vote_key(r)
            v = known.get((r["kind"], key))
            if v is None:
                title = core.tmdb_title(r["name"])
                if core.norm(title):
                    todo.append((r["kind"], key, title, r["year"] or ""))
            elif v["votes"] >= TIP_VOTES:
                good.append(((v["votes"] * v["avg"] + 50 * 6.5) / (v["votes"] + 50), r))
        if todo and vote_busy.acquire(blocking=False):
            threading.Thread(target=fetch_votes, args=(todo[:120],), daemon=True).start()
        good.sort(key=lambda x: -x[0])
        return jsonify(items=[core.jitem(r) for _, r in good[:40]], tmdb=True, pending=len(todo))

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
        restore = d.get("restore")
        if restore is None and (st not in core.PRIO or op not in ("add", "remove")):
            core.abort(400)
        n, prev = 0, []
        for it in (restore if restore is not None else d.get("items") or [])[:300]:
            kind, ext = it.get("kind"), str(it.get("ext_id"))
            if kind not in ("vod", "series"):
                continue
            cur = Q("select status from state where profile_id=? and kind=? and ext_id=?", p["id"], kind, ext)
            act = {r["status"] for r in Q("select status from state_extra where profile_id=? and kind=? and ext_id=?", p["id"], kind, ext)}
            if cur and cur[0]["status"]:
                act.add(cur[0]["status"])
            if restore is not None:
                want = [x for x in (it.get("set") or []) if x in core.PRIO]
                if set(want) == act:
                    continue
                body = dict(kind=kind, ext_id=ext, set=want)
            elif (op == "add") == (st in act):
                continue
            else:
                body = dict(kind=kind, ext_id=ext, toggle=st)
            with app.test_request_context("/api/state", method="POST", headers={"X-Profile": p["slug"]}, json=body):
                core.g.auth_profile = p
                before = core.api_state().get_json()["prev"]
            prev.append(dict(kind=kind, ext_id=ext, set=before))
            n += 1
        return jsonify(ok=True, changed=n, prev=prev)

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
    @app.get("/api/my/export")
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

    @app.post("/api/my/import")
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
