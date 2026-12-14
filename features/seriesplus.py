"""Seriesplus: seriecontrole (TMDB-seizoenen vs. provider), filmreeksen (collecties) en trailers.

Gebruikt alleen reeds opgeslagen provider-details (items.details); haalt nooit extra provider-verbindingen op.
Zonder TMDB-sleutel doet de module niets (behalve bestaande cache tonen)."""
import json
import os
import threading
import time
from datetime import date, datetime

WEEK = 7 * 86400
MIN_GAP = 0.35          # seconden tussen TMDB-aanroepen (~3 per seconde)
BUDGET = 40             # max. TMDB-aanroepen per portie
SNAP_TTL = 60

SCHEMA = """
create table if not exists seriesplus_tv(tmdb_id integer primary key, fetched integer, name text, status text,
 next_air text, last_air text);
create table if not exists seriesplus_season(tmdb_id integer, season integer, aired text, total integer, fetched integer,
 primary key(tmdb_id, season));
create table if not exists seriesplus_movie(tmdb_id integer primary key, col_id integer, tried integer);
create table if not exists seriesplus_collection(col_id integer primary key, name text, parts text, fetched integer);
create table if not exists seriesplus_trailer(kind text, tmdb_id integer, yt text, tried integer, primary key(kind, tmdb_id));
"""


def register(core):
    Q, X = core.Q, core.X
    con = core.db()
    con.executescript(SCHEMA)
    con.commit()
    con.close()

    # ---------- TMDB met eigen tempo ----------
    gap_lock = threading.Lock()
    last_call = [0.0]

    def T(path, **p):
        with gap_lock:
            w = MIN_GAP - (time.time() - last_call[0])
            if w > 0:
                time.sleep(w)
            last_call[0] = time.time()
        return core.tmdb(path, **p)

    # ---------- snapshot (geheugencache van alle kleine tabellen) ----------
    snap_lock = threading.Lock()
    snap = {"t": 0}

    def snapshot(force=False):
        if not force and time.time() - snap["t"] < SNAP_TTL:
            return snap
        with snap_lock:
            if not force and time.time() - snap["t"] < SNAP_TTL:
                return snap
            tv = {r["tmdb_id"]: dict(r) for r in Q("select * from seriesplus_tv")}
            seasons = {}
            for r in Q("select * from seriesplus_season"):
                try:
                    aired = json.loads(r["aired"] or "[]")
                except ValueError:
                    aired = []
                seasons.setdefault(r["tmdb_id"], {})[r["season"]] = (aired, r["total"] or 0)
            cols, part2col = {}, {}
            for r in Q("select * from seriesplus_collection"):
                try:
                    parts = json.loads(r["parts"] or "[]")
                except ValueError:
                    parts = []
                cols[r["col_id"]] = dict(name=r["name"], parts=parts)
                for pt in parts:
                    part2col[pt["id"]] = r["col_id"]
            movie = {r["tmdb_id"]: r["col_id"] for r in Q("select tmdb_id, col_id from seriesplus_movie where col_id is not null")}
            have = {r[0] for r in Q("select distinct tmdb_id from items where kind='vod' and removed_at is null and tmdb_id is not null "
                                    "and provider_id in (select id from providers where enabled=1)")}
            followed = {r[0] for r in Q("select distinct s.ext_id from state s where s.kind='series' and s.status in ('want','bezig')")}
            snap.update(tv=tv, seasons=seasons, cols=cols, part2col=part2col, movie=movie, have=have,
                        followed=followed, t=time.time(), res={})
            return snap

    def drop_snap():
        snap["t"] = 0

    today = lambda: date.today().isoformat()  # noqa: E731

    def ranges(nums):
        nums = sorted(set(nums))
        out, i = [], 0
        while i < len(nums):
            j = i
            while j + 1 < len(nums) and nums[j + 1] == nums[j] + 1:
                j += 1
            out.append(str(nums[i]) if i == j else f"{nums[i]}–{nums[j]}")
            i = j + 1
        return ", ".join(out)

    # ---------- seriecontrole ----------
    def prov_seasons(details):
        eps = (details or {}).get("episodes") or {}
        out = {}
        groups = eps.items() if isinstance(eps, dict) else enumerate(eps, 1)
        for s, lst in groups:
            for e in (lst if isinstance(lst, list) else [lst]):
                if not isinstance(e, dict):
                    continue
                sn, n = core.inum(e.get("season") or s), core.inum(e.get("episode_num"))
                if sn > 0 and n > 0:
                    out.setdefault(sn, set()).add(n)
        return out

    def check_series(r):
        """Vergelijk TMDB-cache met provider-afleveringen; None als nog niets in de cache staat."""
        sn = snapshot()
        tid = r["tmdb_id"]
        tv = sn["tv"].get(tid)
        if not tv or not r["details"]:
            return None
        key = (r["id"], r["details_at"], tv["fetched"])
        if key in sn["res"]:
            return sn["res"][key]
        try:
            prov = prov_seasons(json.loads(r["details"]))
        except ValueError:
            return None
        tm = sn["seasons"].get(tid, {})
        rows, missing, absent = [], {}, []
        for s in sorted(set(prov) | {k for k, v in tm.items() if v[0]}):
            aired = set(tm.get(s, ([], 0))[0])
            have = prov.get(s, set())
            miss = sorted(aired - have)
            if miss and prov and not have:
                absent.append(s)
            elif miss:
                missing[s] = miss
            rows.append(dict(s=s, have=len(have & aired) if aired else len(have), aired=len(aired) or len(have),
                             miss=ranges(miss), prov=len(have)))
        aired_seasons = [s for s, v in tm.items() if v[0]]
        res = dict(rows=rows, absent=absent, missing={str(k): v for k, v in missing.items()}, prov_max=max(prov) if prov else 0,
                   tmdb_max=max(aired_seasons) if aired_seasons else 0, ended=(tv["status"] or "") in ("Ended", "Canceled"),
                   next_air=tv["next_air"] or "", status=tv["status"] or "")
        sn["res"][key] = res
        return res

    def seen_max(pid, ext_id):
        r = Q("select max(e.season) from state s join eps e on e.ep_id=s.ext_id where s.profile_id=? and s.kind='ep' "
              "and s.status='seen' and e.series_ext=?", pid, ext_id)
        return (r[0][0] or 0) if r else 0

    def series_badges(r, res, pid=None):
        b = []
        if res["absent"]:
            b.append(dict(t=("seizoen %s ontbreekt bij provider" if len(res["absent"]) == 1 else "seizoenen %s ontbreken bij provider")
                          % ", ".join(map(str, res["absent"])), k="warn"))
        if res["missing"]:
            if len(res["missing"]) == 1:
                s, nums = next(iter(res["missing"].items()))
                one = len(res["rows"]) == 1
                b.append(dict(t=f"mist aflevering {ranges(nums)}" if one else f"mist S{s} afl. {ranges(nums)}", k="warn"))
            else:
                b.append(dict(t="mist " + "; ".join(f"S{s} afl. {ranges(n)}" for s, n in res["missing"].items()), k="warn"))
        elif not res["absent"] and res["tmdb_max"] and res["prov_max"]:
            b.append(dict(t="serie compleet" if res["ended"] else f"seizoen {res['tmdb_max']} compleet", k="ok"))
        if pid and res["prov_max"]:
            sm = seen_max(pid, r["ext_id"])
            if sm and res["prov_max"] > sm:
                b.append(dict(t=f"nieuw seizoen bij provider (S{res['prov_max']})", k="info"))
        return b

    # ---------- filmreeksen ----------
    def col_info(tid):
        """(col_id, naam, delen[{id,title,date,have,pos,released}]) of None."""
        sn = snapshot()
        cid = sn["movie"].get(tid) or sn["part2col"].get(tid)
        c = sn["cols"].get(cid)
        if not c or len(c["parts"]) < 2:
            return None
        td = today()
        parts = sorted(c["parts"], key=lambda p: (p.get("date") or "9999", p["id"]))
        out = []
        for i, p in enumerate(parts, 1):
            out.append(dict(id=p["id"], title=p.get("title") or "", date=p.get("date") or "", pos=i,
                            have=p["id"] in sn["have"], released=bool(p.get("date")) and p["date"] <= td))
        return cid, c["name"], out

    def movie_badges(parts):
        miss = [p["pos"] for p in parts if p["released"] and not p["have"]]
        if not miss:
            return []
        return [dict(t=("deel %s ontbreekt" if len(miss) == 1 else "delen %s ontbreken") % ", ".join(map(str, miss)), k="warn")]

    def jitem_hook(r):
        tid = r["tmdb_id"]
        if not tid:
            return {}
        if r["kind"] == "series":
            res = check_series(r)
            if not res:
                return {}
            pid = None
            try:
                pid = core.cur_profile()["id"]
            except Exception:  # noqa: BLE001
                pass
            return dict(sp_badges=series_badges(r, res, pid),
                        sp=dict(kind="series", rows=res["rows"], ended=res["ended"], next_air=res["next_air"], status=res["status"]))
        ci = col_info(tid)
        if not ci:
            return {}
        cid, name, parts = ci
        return dict(sp_badges=movie_badges(parts), sp=dict(kind="movie", col=name, parts=parts))

    core.EXT["jitem"].append(jitem_hook)

    # ---------- virtuele categorie '★ Reeksen' (vod, n=7) ----------
    def virt_reeksen(pid, kind):
        sn = snapshot()
        tids = {r[0] for r in Q("select i.tmdb_id from items i join state s on s.profile_id=? and s.kind='vod' and s.ext_id=i.ext_id "
                                "where s.status in ('seen','want','bezig') and i.tmdb_id is not null", pid)}
        cids = {}
        for t in tids:
            c = sn["movie"].get(t) or sn["part2col"].get(t)
            if c and len(sn["cols"].get(c, {}).get("parts", [])) >= 2:
                cids[c] = None
        if not cids:
            return []
        ids = {p["id"] for c in cids for p in sn["cols"][c]["parts"]}
        rows = core.fetch_items(pid, "vod", limit=None, extra=f"i.tmdb_id in ({','.join('?' * len(ids))})", extra_args=tuple(ids))
        order = {}
        for c in cids:
            for p in sn["cols"][c]["parts"]:
                order[p["id"]] = (sn["cols"][c]["name"].lower(), p.get("date") or "9999")
        rows = sorted(rows, key=lambda r: order.get(r["tmdb_id"], ("", "")) + (r["name"],))
        return core.dedupe(rows)

    core.EXT["virt"].append((7, "★ Reeksen", ("vod",), virt_reeksen))

    # ---------- trailers ----------
    fail = {}

    def pick_trailer(res):
        best, bs = "", -1
        for v in res.get("results") or []:
            if v.get("site") != "YouTube" or not v.get("key"):
                continue
            sc = (4 if v.get("type") == "Trailer" else 1 if v.get("type") == "Teaser" else 0) * 10
            sc += 3 if v.get("official") else 0
            sc += 2 if v.get("iso_639_1") == "nl" else 1 if v.get("iso_639_1") == "en" else 0
            if sc > bs:
                best, bs = v["key"], sc
        return best

    def fetch_trailer(kind, tid):
        path = f"/{'movie' if kind == 'vod' else 'tv'}/{tid}/videos"
        yt = pick_trailer(T(path, language="nl-NL", include_video_language="nl,en"))
        X("insert or replace into seriesplus_trailer values(?,?,?,?)", kind, tid, yt, int(time.time()))
        return yt

    def trailer_for(kind, tid):
        row = Q("select yt, tried from seriesplus_trailer where kind=? and tmdb_id=?", kind, tid)
        now = int(time.time())
        if row and (row[0]["yt"] or row[0]["tried"] > now - 30 * 86400):
            return row[0]["yt"] or ""
        if not core.tmdb_enabled() or fail.get((kind, tid), 0) > now - 600:
            return ""
        try:
            return fetch_trailer(kind, tid)
        except Exception:  # noqa: BLE001
            fail[(kind, tid)] = now
            return ""

    orig_details = core.ensure_details
    if not getattr(orig_details, "_seriesplus", False):
        def ensure_details(r):
            d = orig_details(r)
            try:
                tid = r["tmdb_id"]
                if not tid or not isinstance(d, dict):
                    return d
                info = d.get("info")
                if isinstance(info, dict) and info.get("youtube_trailer"):
                    return d
                yt = trailer_for(r["kind"], tid)
                if yt:
                    d = dict(d)
                    d["info"] = dict(info if isinstance(info, dict) else {}, youtube_trailer=yt)
            except Exception:  # noqa: BLE001
                pass
            return d
        ensure_details._seriesplus = True
        core.ensure_details = ensure_details

    # ---------- achtergrondwerk (kleine porties) ----------
    job_lock = threading.Lock()

    def refresh_series(tid, budget):
        used = 1
        d = T(f"/tv/{tid}")
        now = int(time.time())
        lna = d.get("last_episode_to_air") or {}
        nna = d.get("next_episode_to_air") or {}
        X("insert or replace into seriesplus_tv values(?,?,?,?,?,?)", tid, now, d.get("name") or "", d.get("status") or "",
          nna.get("air_date") or "", lna.get("air_date") or "")
        td = today()
        nums = sorted(s["season_number"] for s in d.get("seasons") or []
                      if s.get("season_number", 0) > 0 and s.get("air_date") and s["air_date"] <= td)
        known = {r["season"] for r in Q("select season from seriesplus_season where tmdb_id=?", tid)}
        want = [n for n in nums if n not in known] + nums[-2:]
        for n in dict.fromkeys(want):
            if used >= budget:
                break
            sd = T(f"/tv/{tid}/season/{n}")
            used += 1
            eps = sd.get("episodes") or []
            aired = sorted(e["episode_number"] for e in eps if e.get("air_date") and e["air_date"] <= td and e.get("episode_number"))
            X("insert or replace into seriesplus_season values(?,?,?,?,?)", tid, n, json.dumps(aired), len(eps), now)
        return used

    def refresh_movie(tid):
        d = T(f"/movie/{tid}")
        col = d.get("belongs_to_collection") or {}
        X("insert or replace into seriesplus_movie values(?,?,?)", tid, col.get("id"), int(time.time()))
        return col.get("id")

    def refresh_collection(cid):
        d = T(f"/collection/{cid}")
        parts = [dict(id=p["id"], title=p.get("title") or "", date=p.get("release_date") or "")
                 for p in d.get("parts") or [] if p.get("id")]
        X("insert or replace into seriesplus_collection values(?,?,?,?)", cid, d.get("name") or "", json.dumps(parts), int(time.time()))

    def run_portion():
        """Eén portie werk; geeft het aantal uitgevoerde TMDB-aanroepen. Niets zonder sleutel of als er al een portie loopt."""
        if not core.tmdb_enabled() or not job_lock.acquire(blocking=False):
            return 0
        used = 0
        try:
            now = int(time.time())
            # 1. gevolgde series (status want/bezig in een profiel), max. 1x per week
            todo = Q("select i.tmdb_id from items i join state s on s.kind='series' and s.ext_id=i.ext_id and s.status in ('want','bezig') "
                     "left join seriesplus_tv t on t.tmdb_id=i.tmdb_id where i.kind='series' and i.removed_at is null "
                     "and i.tmdb_id is not null and coalesce(t.fetched,0)<? group by i.tmdb_id order by coalesce(t.fetched,0) limit 6",
                     now - WEEK)
            for r in todo:
                if used >= BUDGET:
                    break
                try:
                    used += refresh_series(r[0], BUDGET - used)
                except Exception:  # noqa: BLE001
                    used += 1
                    break
            # 2. films: eerst die in lijst/gezien, dan populaire (beoordeling >= 7); collectie per film max. 1x per 90 dagen
            if used < BUDGET:
                movies = Q("select i.tmdb_id, max(exists(select 1 from state s where s.kind='vod' and s.ext_id=i.ext_id "
                           "and s.status in ('want','seen','bezig'))) pri from items i where i.kind='vod' and i.removed_at is null "
                           "and i.tmdb_id is not null and (coalesce(i.rating,0)>=7 or exists(select 1 from state s where s.kind='vod' "
                           "and s.ext_id=i.ext_id and s.status in ('want','seen','bezig'))) "
                           "and not exists(select 1 from seriesplus_movie m where m.tmdb_id=i.tmdb_id and m.tried>?) "
                           "group by i.tmdb_id order by pri desc, max(coalesce(i.rating,0)) desc limit 15", now - 90 * 86400)
                for r in movies:
                    if used >= BUDGET:
                        break
                    try:
                        refresh_movie(r[0])
                        used += 1
                    except Exception:  # noqa: BLE001
                        used += 1
                        break
            # 3. collecties zonder cache of ouder dan een week
            if used < BUDGET:
                cols = Q("select distinct m.col_id from seriesplus_movie m left join seriesplus_collection c on c.col_id=m.col_id "
                         "where m.col_id is not null and coalesce(c.fetched,0)<? limit 6", now - WEEK)
                for r in cols:
                    if used >= BUDGET:
                        break
                    try:
                        refresh_collection(r[0])
                        used += 1
                    except Exception:  # noqa: BLE001
                        used += 1
                        break
            # 4. trailers van gevolgde series en films uit mijn lijst/gezien
            if used < BUDGET:
                tr = Q("select i.kind, i.tmdb_id from items i join state s on s.kind=i.kind and s.ext_id=i.ext_id "
                       "and s.status in ('want','bezig','seen') left join seriesplus_trailer t on t.kind=i.kind and t.tmdb_id=i.tmdb_id "
                       "where i.removed_at is null and i.tmdb_id is not null and coalesce(t.tried,0)<? "
                       "group by i.kind, i.tmdb_id limit 10", now - 30 * 86400)
                for r in tr:
                    if used >= BUDGET:
                        break
                    try:
                        fetch_trailer(r["kind"], r["tmdb_id"])
                    except Exception:  # noqa: BLE001
                        pass
                    used += 1
        finally:
            job_lock.release()
            drop_snap()
        return used

    def bg_portion():
        threading.Thread(target=lambda: run_portion(), daemon=True).start()

    core.EXT["after_sync"].append(bg_portion)

    def night_loop():
        time.sleep(60)
        while True:
            try:
                busy = datetime.now().hour in (1, 2, 3, 4, 5) and run_portion() > 0
            except Exception:  # noqa: BLE001
                busy = False
            time.sleep(20 if busy else 900)

    if os.environ.get("NO_SYNC") != "1":
        threading.Thread(target=night_loop, daemon=True).start()

    # ---------- API ----------
    @core.app.get("/api/seriesplus/follow")
    def sp_follow():
        p = core.cur_profile()
        sn = snapshot()
        out = []
        for st in ("bezig", "want"):
            for r in core.fetch_items(p["id"], "series", status=st, limit=None, order="name"):
                out.append((st, r))
        seen = {r[0]: r[1] for r in Q("select e.series_ext, count(*) from state s join eps e on e.ep_id=s.ext_id "
                                      "where s.profile_id=? and s.kind='ep' and s.status='seen' group by e.series_ext", p["id"])}
        res = []
        for st, r in out:
            j = core.jitem(r)
            j["seen_eps"] = seen.get(r["ext_id"], 0)
            j["checked"] = bool(r["tmdb_id"] and r["tmdb_id"] in sn["tv"])
            j["tmdb_status"] = (sn["tv"].get(r["tmdb_id"]) or {}).get("status", "")
            res.append(j)
        return core.jsonify(items=res, tmdb=core.tmdb_enabled())

    @core.app.post("/api/seriesplus/run")
    def sp_run():
        return core.jsonify(calls=run_portion())

    core.sp_snapshot = snapshot  # voor tests
