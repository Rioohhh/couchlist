"""Eigen playlists per profiel: series/films aan een zelfgekozen lijst toevoegen die als categorie op de tv verschijnt.

Tabellen: pl_list(id, profile_id, name), pl_item(list_id, kind, ext_id).
Elke lijst krijgt per profiel een slot 10..19 (categorie-id VCAT+slot), dus maximaal 10 lijsten per profiel.
"""
import json
import time

SLOT0, MAXL = 10, 10


def register(core):
    Q, X, app = core.Q, core.X, core.app
    con = core.db()
    con.executescript("""
    create table if not exists pl_list(id integer primary key, profile_id integer, name text, created integer);
    create table if not exists pl_item(list_id integer, kind text, ext_id text, primary key(list_id, kind, ext_id));
    """)
    for col in ("src text", "src_id text", "src_note text", "src_ts integer", "smart text"):
        try:
            con.execute(f"alter table pl_list add column {col}")
        except Exception:  # noqa: BLE001  (bestaat al)
            pass
    con.commit()
    con.close()

    def lists(pid):
        return Q("select * from pl_list where profile_id=? order by id", pid)

    def slot(pid, lid):
        ids = [r["id"] for r in lists(pid)]
        return SLOT0 + ids.index(lid) if lid in ids else None

    def smart_filter(l):
        try:
            return json.loads(l["smart"]) if l["smart"] else None
        except (ValueError, TypeError):
            return None

    def smart_rows(pid, kind, f):
        """Slimme playlist: vult zichzelf op basis van een zoekfilter (taal, jaar, beoordeling, categorienaam, ...)."""
        if f.get("kind") in ("vod", "series") and f["kind"] != kind:
            return []
        ex, ar = [], []
        yf, yt = str(f.get("year_from") or ""), str(f.get("year_to") or "")
        if yf.isdigit():
            ex.append("cast(nullif(i.year,'') as integer)>=?")
            ar.append(int(yf))
        if yt.isdigit():
            ex.append("cast(nullif(i.year,'') as integer)<=?")
            ar.append(int(yt))
        try:
            mr = float(f.get("min_rating") or 0)
        except (ValueError, TypeError):
            mr = 0
        if mr > 0:
            ex.append("i.rating>=?")
            ar.append(mr)
        cl = str(f.get("cat_like") or "").strip().lower()[:40]
        if cl:
            ex.append("lower(i.cat_name) like ?")
            ar.append(f"%{cl}%")
        order = f.get("order") if f.get("order") in ("new", "name", "rating", "year") else "rating"
        days = int(f["days"]) if str(f.get("days") or "").isdigit() and int(f["days"]) > 0 else None
        langs = ",".join(str(x).upper() for x in (f.get("lang") or []) if str(x).strip())
        rows = core.fetch_items(pid, kind, q=str(f.get("q") or "")[:60], lang=langs or None, days=days, order=order,
                                status="unseen" if f.get("unseen") else None, extra=" and ".join(ex), extra_args=ar,
                                limit=400)
        return core.dedupe(rows)

    def rows_for(pid, kind, lid):
        l = Q("select * from pl_list where id=?", lid)
        f = smart_filter(l[0]) if l else None
        if f is not None:
            return smart_rows(pid, kind, f)
        mem = [r["ext_id"] for r in Q("select ext_id from pl_item where list_id=? and kind=?", lid, kind)]
        if not mem:
            return []
        ph = ",".join("?" * len(mem))
        extra = f"i.ext_id in ({ph})"
        try:  # ook andere versies (taal/kwaliteit) van dezelfde titel meenemen; dedupe kiest de beste
            extra = (f"(i.ext_id in ({ph}) or i.id in (select v2.item_id from versions_item v2 where v2.group_key in "
                     f"(select v.group_key from items i2 join versions_item v on v.item_id=i2.id "
                     f"where i2.kind=? and i2.ext_id in ({ph}) and v.group_key is not null)))")
            args = mem + [kind] + mem
            rows = core.fetch_items(pid, kind, extra=extra, extra_args=args, limit=None, order="name")
        except Exception:  # noqa: BLE001
            rows = core.fetch_items(pid, kind, extra=f"i.ext_id in ({ph})", extra_args=mem, limit=None, order="name")
        return core.dedupe(rows)

    def dyn(pid, kind):
        out = []
        # slot (= categorie-id) blijft op aanmaakvolgorde, alleen de volgorde op de tv is alfabetisch
        for i, l in sorted(enumerate(lists(pid)[:MAXL]), key=lambda x: x[1]["name"].lower()):
            out.append((SLOT0 + i, l["name"], rows_for(pid, kind, l["id"])))
        return out

    core.EXT["virt_dyn"].append(dyn)

    def siblings(kind, ext):
        """De titel zelf plus zijn andere versies (taal/kwaliteit)."""
        try:
            from features.groupstate import _siblings
            con = core.db()
            try:
                return [ext] + [str(x) for x in _siblings(con, kind, ext)]
            finally:
                con.close()
        except Exception:  # noqa: BLE001
            return [ext]

    @app.get("/api/playlists")
    def pl_get():
        p = core.cur_profile()
        res = []
        for l in sorted(lists(p["id"]), key=lambda x: x["name"].lower()):
            it = Q("select kind, ext_id from pl_item where list_id=?", l["id"])
            manual = not l["src"] and smart_filter(l) is None
            has = [[r["kind"], s] for r in it for s in siblings(r["kind"], r["ext_id"])] if manual else []
            res.append(dict(id=l["id"], name=l["name"], items=[[r["kind"], r["ext_id"]] for r in it], has=has,
                            src=l["src"] or "", src_note=l["src_note"] or "", src_ts=l["src_ts"] or 0,
                            smart=smart_filter(l)))
        return core.jsonify(lists=res, max=MAXL)

    @app.post("/api/playlists")
    def pl_create():
        p = core.cur_profile()
        d = core.request.get_json(force=True)
        name = (d.get("name") or "").strip()[:40]
        if not name:
            core.abort(400)
        if len(lists(p["id"])) >= MAXL:
            return core.jsonify(ok=False, error=f"Maximaal {MAXL} playlists per profiel."), 400
        if any(l["name"].lower() == name.lower() for l in lists(p["id"])):
            return core.jsonify(ok=False, error="Die naam bestaat al."), 400
        sm = d.get("smart")
        sm = json.dumps(sm, ensure_ascii=False) if isinstance(sm, dict) else None
        cur = X("insert into pl_list(profile_id,name,created,smart) values(?,?,?,?)", p["id"], name, int(time.time()), sm)
        return core.jsonify(ok=True, id=cur.lastrowid)

    @app.post("/api/playlists/preview")
    def pl_preview():
        p = core.cur_profile()
        f = (core.request.get_json(force=True, silent=True) or {}).get("smart") or {}
        res = {}
        for k in core.KINDS:
            rows = smart_rows(p["id"], k, f)
            res[k] = dict(n=len(rows), names=[r["name"] for r in rows[:8]])
        return core.jsonify(ok=True, **res)

    def own(lid):
        p = core.cur_profile()
        r = Q("select * from pl_list where id=? and profile_id=?", lid, p["id"])
        if not r:
            core.abort(404)
        return r[0]

    @app.post("/api/playlists/<int:lid>")
    def pl_edit(lid):
        own(lid)
        d = core.request.get_json(force=True)
        if isinstance(d.get("smart"), dict):
            X("update pl_list set smart=? where id=?", json.dumps(d["smart"], ensure_ascii=False), lid)
        if "name" in d:
            name = (d.get("name") or "").strip()[:40]
            if not name:
                core.abort(400)
            X("update pl_list set name=? where id=?", name, lid)
        return core.jsonify(ok=True)

    @app.post("/api/playlists/<int:lid>/copy")
    def pl_copy(lid):
        """Kopieer een lijst naar een ander profiel (bv. 'kijken met z'n tweeën')."""
        l = own(lid)
        to = core.profile_by_slug(str((core.request.get_json(force=True) or {}).get("slug") or ""))
        if not to or to["id"] == l["profile_id"]:
            core.abort(400)
        if len(lists(to["id"])) >= MAXL:
            return core.jsonify(ok=False, error="Dat profiel heeft al het maximum aantal playlists."), 400
        name, n = l["name"], 1
        while any(x["name"].lower() == name.lower() for x in lists(to["id"])):
            n += 1
            name = f"{l['name']} {n}"[:40]
        nid = X("insert into pl_list(profile_id,name,created,smart) values(?,?,?,?)", to["id"], name, int(time.time()), l["smart"]).lastrowid
        X("insert or ignore into pl_item select ?,kind,ext_id from pl_item where list_id=?", nid, lid)
        return core.jsonify(ok=True)

    @app.delete("/api/playlists/<int:lid>")
    def pl_del(lid):
        own(lid)
        X("delete from pl_item where list_id=?", lid)
        X("delete from pl_list where id=?", lid)
        return core.jsonify(ok=True)

    @app.post("/api/playlists/<int:lid>/item")
    def pl_item(lid):
        own(lid)
        d = core.request.get_json(force=True)
        kind, ext = d.get("kind"), str(d.get("ext_id"))
        if own(lid)["src"]:
            return core.jsonify(ok=False, error="Deze playlist wordt beheerd vanuit Trakt."), 409
        if own(lid)["smart"]:
            return core.jsonify(ok=False, error="Dit is een slimme playlist: die vult zichzelf via het filter."), 409
        if kind not in ("vod", "series"):
            core.abort(400)
        if d.get("on", True):
            X("insert or ignore into pl_item values(?,?,?)", lid, kind, ext)
        else:
            for e in siblings(kind, ext):
                X("delete from pl_item where list_id=? and kind=? and ext_id=?", lid, kind, e)
        return core.jsonify(ok=True)

    @app.get("/api/playlists/<int:lid>/items")
    def pl_items(lid):
        l = own(lid)
        out = []
        f = smart_filter(l)
        if f is not None:
            p = core.cur_profile()
            for k in core.KINDS:
                for r in smart_rows(p["id"], k, f)[:200]:
                    out.append(dict(id=r["id"], kind=k, ext_id=r["ext_id"], name=r["name"], year=r["year"], poster=bool(r["poster"])))
            return core.jsonify(items=out, smart=True)
        for m in Q("select kind, ext_id from pl_item where list_id=?", lid):
            r = Q("select id, name, year, poster from items where kind=? and ext_id=? order by removed_at is not null limit 1",
                  m["kind"], m["ext_id"])
            if r:
                out.append(dict(id=r[0]["id"], kind=m["kind"], ext_id=m["ext_id"], name=r[0]["name"], year=r[0]["year"],
                                poster=bool(r[0]["poster"])))
            else:
                out.append(dict(id=0, kind=m["kind"], ext_id=m["ext_id"], name="(niet meer beschikbaar)", year="", poster=False))
        out.sort(key=lambda x: x["name"].lower())
        return core.jsonify(items=out)
