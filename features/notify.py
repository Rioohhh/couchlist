"""Meldingen & beheer: extra kanalen (Telegram/ntfy/webhook), stille uren, wijzigingsmeldingen,
Home Assistant-samenvatting, back-up/export/import.
Zie features/README.md. Eigen tabellen beginnen met notify_."""
from lang import L
import hmac
import io
import json
import os
import re
import secrets
import sqlite3
import time
from pathlib import Path

import requests
from flask import Response, abort, jsonify, request, send_file

CHANNELS = ("whatsapp", "telegram", "ntfy", "webhook")
TG_API = os.environ.get("NOTIFY_TELEGRAM_API", "https://api.telegram.org").rstrip("/")
DAY = 86400


def register(core):  # noqa: C901
    PSEUDO = core.PSEUDO
    Q, X, app = core.Q, core.X, core.app
    cget, cset = core.cfg_get, core.cfg_set
    BACKUPS = core.DATA / "backups"

    con = core.db()
    con.executescript("""
    create table if not exists notify_target(profile_id integer primary key, channel text default 'whatsapp',
      cfg text default '{}', quiet_start integer, quiet_end integer);
    create table if not exists notify_queue(id integer primary key, profile_id integer, text text, ts integer);
    create table if not exists notify_snap(gen integer, provider_id integer, kind text, cat_id text, cat_name text, n integer);
    create table if not exists notify_log(id integer primary key, ts integer, type text, text text, sent integer);
    create table if not exists notify_req(id integer primary key, profile_id integer, title text, kind text default 'all',
      created integer, status text default 'pending', watch_id integer, decided integer, ip text);
    """)
    con.commit()
    con.close()

    # ---------- hulpjes ----------
    def now():
        return int(time.time())

    def today():
        return time.strftime("%Y-%m-%d")

    def profile(pid):
        r = Q("select * from profiles where id=?", pid)
        return r[0] if r else None

    def get_tgt(pid):
        r = Q("select * from notify_target where profile_id=?", pid)
        if not r:
            return dict(channel="whatsapp", cfg={}, qs=None, qe=None)
        try:
            cfg = json.loads(r[0]["cfg"] or "{}")
        except ValueError:
            cfg = {}
        ch = r[0]["channel"] if r[0]["channel"] in CHANNELS else "whatsapp"
        return dict(channel=ch, cfg=cfg, qs=r[0]["quiet_start"], qe=r[0]["quiet_end"])

    def is_quiet(t, h=None):
        qs, qe = t["qs"], t["qe"]
        if qs is None or qe is None or qs == qe:
            return False
        h = time.localtime().tm_hour if h is None else h
        return (qs <= h < qe) if qs < qe else (h >= qs or h < qe)

    def set_err(pid, ch, err):
        cset(f"notify_err_{pid}_{ch}", err or "")

    def post_json(url, **kw):
        # Geen foutdetails bewaren: URL's en tokens zijn geheim.
        return requests.post(url, timeout=20, headers={"Connection": "close"}, **kw)

    def deliver(prof, ch, text, cfg):
        """Verstuurt direct via kanaal ch. Geeft (ok, fout) terug; geheimen komen nooit in de fout."""
        try:
            if ch == "whatsapp":
                return core.wa_send(core.wa_target(prof), text)
            elif ch == "telegram":
                c = cfg.get("telegram") or {}
                if not c.get("token") or not c.get("chat_id"):
                    return False, "token of chat-id ontbreekt"
                r = post_json(f"{TG_API}/bot{c['token']}/sendMessage", json={"chat_id": c["chat_id"], "text": text})
            elif ch == "ntfy":
                c = cfg.get("ntfy") or {}
                if not c.get("topic"):
                    return False, "topic ontbreekt"
                h = {"Title": "Couchlist", "Connection": "close"}
                if c.get("token"):
                    h["Authorization"] = "Bearer " + c["token"]
                srv = (c.get("server") or "https://ntfy.sh").rstrip("/")
                r = requests.post(f"{srv}/{c['topic']}", data=text.encode("utf-8"), headers=h, timeout=20)
            elif ch == "webhook":
                c = cfg.get("webhook") or {}
                if not c.get("url"):
                    return False, "URL ontbreekt"
                r = post_json(c["url"], json={"text": text, "profile": prof["name"]})
            else:
                return False, "onbekend kanaal"
            ok = r.status_code < 300
            return ok, "" if ok else f"HTTP {r.status_code}"
        except Exception as e:  # noqa: BLE001
            return False, type(e).__name__

    # ---------- 1. kanalen + stille uren ----------
    def sender(prof, text):
        t = get_tgt(prof["id"])
        if t["channel"] == "whatsapp" and not core.wa_target(prof):
            return False
        if is_quiet(t):
            X("insert into notify_queue(profile_id,text,ts) values(?,?,?)", prof["id"], text, now())
            return True
        if t["channel"] == "whatsapp":
            return None
        ok, err = deliver(prof, t["channel"], text, t["cfg"])
        set_err(prof["id"], t["channel"], err)
        return ok

    def dest_key(prof):
        t = get_tgt(prof["id"])
        if t["channel"] == "whatsapp":
            to = core.wa_target(prof)
            return ("whatsapp", to) if to else None
        c = t["cfg"].get(t["channel"]) or {}
        return (t["channel"], json.dumps(c, sort_keys=True)) if c else None

    core.EXT["dest_key"] = [dest_key]
    core.EXT["senders"].append(sender)

    def flush_queue():
        X("delete from notify_queue where ts<?", now() - 3 * DAY)
        for pid in [r[0] for r in Q("select distinct profile_id from notify_queue")]:
            prof, t = profile(pid), get_tgt(pid)
            if not prof or is_quiet(t):
                continue
            rows = Q("select * from notify_queue where profile_id=? order by id", pid)
            if not rows:
                continue
            text = "\n\n".join(r["text"] for r in rows)
            if len(rows) > 1:
                text = f"({len(rows)} uitgestelde meldingen)\n\n" + text
            ok, err = deliver(prof, t["channel"], text, t["cfg"])
            set_err(pid, t["channel"], err)
            if ok:
                X(f"delete from notify_queue where id in ({','.join(str(r['id']) for r in rows)})")

    SECRET = {"telegram": ("token",), "ntfy": ("topic", "token"), "webhook": ("url",)}
    PLAIN = {"telegram": ("chat_id",), "ntfy": ("server",), "webhook": ()}

    @app.get("/api/notify/config")
    def notify_config():
        profs = []
        for p in Q("select * from profiles order by id"):
            t = get_tgt(p["id"])
            d = dict(id=p["id"], name=p["name"], channel=t["channel"], quiet_start=t["qs"], quiet_end=t["qe"],
                     queued=Q("select count(*) from notify_queue where profile_id=?", p["id"])[0][0])
            for ch in SECRET:
                c = t["cfg"].get(ch) or {}
                d[ch] = {k: bool(c.get(k)) for k in SECRET[ch]}
                d[ch].update({k: c.get(k, "") for k in PLAIN[ch]})
                d[ch]["err"] = cget(f"notify_err_{p['id']}_{ch}")
            d["whatsapp"] = dict(err=cget(f"notify_err_{p['id']}_whatsapp"), url_set=core.wa_ready())
            d.update(phone="" if str(p["phone"] or "").startswith(PSEUDO) else (p["phone"] or ""), dest=core.wa_dest(p), digest=bool(p["digest"]))
            profs.append(d)
        first = Q("select id from profiles order by id limit 1")[0][0]
        backups = []
        if BACKUPS.exists():
            for f in sorted(BACKUPS.glob("tracker-*.db"), reverse=True):
                backups.append(dict(name=f.name, size=f.stat().st_size, ts=int(f.stat().st_mtime)))
        return jsonify(
            profiles=profs, group_name=(cget("alert_group_name") or cget("alert_group")), wa_ready=core.wa_ready(), ha_on=ha_on(), ha_token=bool(cget("notify_ha_token")), backups=backups, host=request.host,
            settings=dict(enabled=cget("notify_chg", "1") == "1", thr_loss=int(cget("notify_thr_loss", "300") or 300),
                          thr_cat=int(cget("notify_thr_cat", "10") or 10), thr_fail=int(cget("notify_thr_fail", "3") or 3),
                          admin=int(cget("notify_admin", first) or first)),
            log=[dict(r) for r in Q("select * from notify_log order by id desc limit 15")])

    @app.post("/api/notify/profile/<int:pid>")
    def notify_profile_set(pid):
        prof = profile(pid)
        if not prof:
            abort(404)
        d = request.get_json(force=True) or {}
        t = get_tgt(pid)
        ch = d.get("channel") if d.get("channel") in CHANNELS else t["channel"]
        cfg = t["cfg"]
        for name in SECRET:
            nd = d.get(name)
            if not isinstance(nd, dict):
                continue
            if nd.get("clear"):
                cfg.pop(name, None)
                continue
            cur = cfg.setdefault(name, {})
            for k in PLAIN[name]:
                if k in nd:
                    cur[k] = str(nd[k]).strip()
            for k in SECRET[name]:
                if str(nd.get(k) or "").strip():  # leeg = ongewijzigd
                    cur[k] = str(nd[k]).strip()
            if name == "webhook" and cur.get("url") and not cur["url"].startswith(("http://", "https://")):
                abort(400)
        def hour(v):
            try:
                v = int(v)
                return v if 0 <= v <= 23 else None
            except (TypeError, ValueError):
                return None
        qs, qe = (hour(d.get("quiet_start")), hour(d.get("quiet_end"))) if ("quiet_start" in d or "quiet_end" in d) else (t["qs"], t["qe"])
        X("insert or replace into notify_target values(?,?,?,?,?)", pid, ch, json.dumps(cfg), qs, qe)
        if d.get("dest") in ("own", "group"):
            cset(f"wa_dest_{pid}", d["dest"])
        if (ch != "whatsapp" or d.get("dest") == "group") and not (prof["phone"] or "").strip():
            X("update profiles set phone=? where id=?", PSEUDO + str(pid).zfill(4), pid)
        return jsonify(ok=True)

    @app.post("/api/notify/test")
    def notify_test():
        d = request.get_json(force=True) or {}
        prof = profile(int(d.get("profile_id") or 0))
        if not prof or d.get("channel") not in CHANNELS:
            abort(400)
        t = get_tgt(prof["id"])
        ok, err = deliver(prof, d["channel"], L("📺 Testbericht van Couchlist: dit kanaal werkt."), t["cfg"])
        set_err(prof["id"], d["channel"], err)
        return jsonify(ok=ok, error=err)

    @app.post("/api/notify/settings")
    def notify_settings():
        d = request.get_json(force=True) or {}
        if "enabled" in d:
            cset("notify_chg", "1" if d["enabled"] else "0")
        for k, key, lo, hi in (("thr_loss", "notify_thr_loss", 1, 1000000), ("thr_cat", "notify_thr_cat", 1, 1000000),
                               ("thr_fail", "notify_thr_fail", 1, 50)):
            if k in d:
                cset(key, max(lo, min(hi, core.inum(d[k]) or lo)))
        if d.get("admin") and profile(int(d["admin"])):
            cset("notify_admin", int(d["admin"]))
        return jsonify(ok=True)

    # ---------- 2. wijzigingsmeldingen ----------
    def log_note(typ, text, sent):
        X("insert into notify_log(ts,type,text,sent) values(?,?,?,?)", now(), typ, text, 1 if sent else 0)
        X("delete from notify_log where id<(select max(id) from notify_log)-100")

    def admin_profile():
        a = cget("notify_admin")
        p = profile(int(a)) if a and str(a).isdigit() else None
        return p or Q("select * from profiles order by id limit 1")[0]

    def alert_admin(typ, text, daily=True):
        """Maximaal 1 melding per soort per dag (daily=True)."""
        if daily:
            if cget(f"notify_day_{typ}") == today():
                return False
            cset(f"notify_day_{typ}", today())
        ok = core.send_alert(admin_profile(), text)
        log_note(typ, text, ok)
        return ok

    def check_changes():
        pname = {r["id"]: r["name"] for r in Q("select id,name from providers")}
        enabled = cget("notify_chg", "1") == "1"
        thr_loss = int(cget("notify_thr_loss", "300") or 300)
        thr_cat = int(cget("notify_thr_cat", "10") or 10)
        thr_fail = int(cget("notify_thr_fail", "3") or 3)
        nm = {"vod": "films", "series": "series"}

        # a) mislukte syncs achter elkaar
        if enabled:
            lines, last_id = [], 0
            for pid, name in pname.items():
                for kind in core.KINDS:
                    runs = Q("select id,ok,error from runs where provider_id=? and kind=? and finished is not null "
                             "order by id desc limit ?", pid, kind, thr_fail)
                    if len(runs) >= thr_fail and all(not r["ok"] for r in runs) and runs[0]["id"] > int(cget("notify_fail_last", "0") or 0):
                        lines.append(L("⚠️ Ophalen van {} ({}) is {}x achter elkaar mislukt: {}", name, L(nm[kind]), thr_fail, (runs[0]["error"] or "")[:120]))
                        last_id = max(last_id, runs[0]["id"])
            if lines and alert_admin("fail", "\n".join(lines)):
                cset("notify_fail_last", last_id)

        # b) verschillen met de vorige ophaalronde
        rid = Q("select coalesce(max(id),0) from runs where ok=1")[0][0]
        if not rid or rid <= int(cget("notify_snap_run", "0") or 0):
            return
        cur = Q("select provider_id pid, kind, cat_id, max(cat_name) cat_name, count(*) n from items "
                "where removed_at is null group by provider_id, kind, cat_id")
        gen = int(cget("notify_gen", "0") or 0)
        prev = Q("select * from notify_snap where gen=?", gen) if gen else []
        new = gen + 1
        con = core.db()
        con.executemany("insert into notify_snap values(?,?,?,?,?,?)",
                        [(new, r["pid"], r["kind"], r["cat_id"], r["cat_name"], r["n"]) for r in cur])
        con.execute("delete from notify_snap where gen<?", (new,))
        con.commit()
        con.close()
        cset("notify_gen", new)
        cset("notify_snap_run", rid)
        if not prev or not enabled:
            return
        ptot, ctot = {}, {}
        for r in prev:
            ptot[(r["provider_id"], r["kind"])] = ptot.get((r["provider_id"], r["kind"]), 0) + r["n"]
        ctot_prev = {(r["provider_id"], r["kind"], r["cat_id"]): (r["n"], r["cat_name"]) for r in prev}
        ntot, ncat = {}, {}
        for r in cur:
            ntot[(r["pid"], r["kind"])] = ntot.get((r["pid"], r["kind"]), 0) + r["n"]
            ncat[(r["pid"], r["kind"], r["cat_id"])] = r["n"]
        loss = []
        for (pid, kind), n in ptot.items():
            if pid in pname and n - ntot.get((pid, kind), 0) >= thr_loss:
                loss.append(L("📉 {} verloor {} {} ({} → {})", pname[pid], n - ntot.get((pid, kind), 0), L(nm[kind]), n, ntot.get((pid, kind), 0)))
        if loss:
            alert_admin("loss", "\n".join(loss))
        gone = []
        for (pid, kind, cid), (n, name) in ctot_prev.items():
            if pid in pname and n >= thr_cat and ncat.get((pid, kind, cid), 0) == 0 and ntot.get((pid, kind), 0) > 0:
                gone.append(L("🗂️ Categorie verdwenen bij {}: {} ({} {})", pname[pid], name, n, L(nm[kind])))
        if gone:
            more = "\n" + L("… en {} meer", len(gone) - 10) if len(gone) > 10 else ""
            alert_admin("catgone", "\n".join(gone[:10]) + more)

    # ---------- 3. Home Assistant ----------
    def ha_on():
        v = cget("notify_ha_on")
        return v == "1" if v in ("0", "1") else bool(cget("notify_ha_token"))

    @app.post("/api/ha/switch")
    def ha_switch():
        cset("notify_ha_on", "1" if (request.get_json(force=True) or {}).get("on") else "0")
        return jsonify(ok=True)

    def ha_ok():
        tok = cget("notify_ha_token")
        return not tok or hmac.compare_digest(tok, request.headers.get("X-Token", ""))

    @app.get("/api/ha/summary")
    def ha_summary():
        if not ha_on():
            return jsonify(error="Home Assistant-koppeling staat uit"), 404
        if not ha_ok():
            return jsonify(error="token ontbreekt of onjuist"), 401
        t0 = now()
        midnight = int(time.mktime(time.localtime(t0)[:3] + (0, 0, 0, 0, 0, -1)))
        newrows = Q("select kind,name,cat_name from items where removed_at is null and baseline=0 and new_date>=? "
                    "and provider_id in (select id from providers where enabled=1) order by new_date desc", midnight)
        provs, lines_used, lines_max = [], 0, 0
        for r in core.provs(False):
            acc = Q("select v from meta where k=?", f"account_{r['id']}")
            ui = json.loads(acc[0]["v"]) if acc else {}
            exp = core.inum(ui.get("exp_date"))
            act, mx = core.inum(ui.get("active_cons")), (r["max_lines"] or core.inum(ui.get("max_connections")) or 1)
            last = Q("select v from meta where k=?", f"last_{r['id']}")
            if r["enabled"]:
                lines_used += act
                lines_max += mx
            provs.append(dict(
                name=r["name"], enabled=bool(r["enabled"]), status=ui.get("status") or "",
                expires=time.strftime("%Y-%m-%d", time.localtime(exp)) if exp else None,
                days_left=(exp - t0) // DAY if exp else None, active_lines=act, max_lines=mx,
                last_sync=int(last[0]["v"]) if last else None,
                vod=Q("select count(*) from items where provider_id=? and kind='vod' and removed_at is null", r["id"])[0][0],
                series=Q("select count(*) from items where provider_id=? and kind='series' and removed_at is null", r["id"])[0][0]))
        profs = []
        for p in Q("select * from profiles order by id"):
            pl = Q("select pl.ts, pl.kind, coalesce(i.name, pl.ext_id) name from plays pl "
                   "left join items i on i.kind=pl.kind and i.ext_id=pl.ext_id where pl.profile_id=? order by pl.ts desc limit 1", p["id"])
            profs.append(dict(name=p["name"], slug=p["slug"],
                              last_watched=dict(title=core.clean(pl[0]["name"]), kind=pl[0]["kind"], ts=pl[0]["ts"]) if pl else None))
        ls = Q("select v from meta where k='last_sync'")
        return jsonify(
            new_today=dict(total=len(newrows), vod=sum(1 for r in newrows if r["kind"] == "vod"),
                           series=sum(1 for r in newrows if r["kind"] == "series"),
                           titles=[core.clean(r["name"]) for r in newrows[:10]]),
            counts=dict(vod=sum(p["vod"] for p in provs if p["enabled"]), series=sum(p["series"] for p in provs if p["enabled"])),
            providers=provs, lines=dict(in_use=lines_used, max=lines_max),
            last_sync=int(ls[0]["v"]) if ls else None, profiles=profs)

    @app.post("/api/ha/token")
    def ha_token():
        d = request.get_json(force=True) or {}
        if d.get("clear"):
            X("delete from meta where k='notify_ha_token'")
            return jsonify(ok=True)
        tok = secrets.token_urlsafe(24)  # eenmalig getoond
        cset("notify_ha_token", tok)
        return jsonify(ok=True, token=tok)

    # ---------- 4. back-up & export ----------
    def make_backup(dest: Path):
        BACKUPS.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(".tmp")
        src, dst = sqlite3.connect(core.DATA / "tracker.db", timeout=30), sqlite3.connect(tmp)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        os.replace(tmp, dest)

    def prune_backups():
        for f in sorted(BACKUPS.glob("tracker-*.db"), reverse=True)[7:]:
            try:
                f.unlink()
            except OSError:
                pass

    def nightly_backup():
        lt = time.localtime()
        if lt.tm_hour < 4 or cget("notify_backup_date") == today():
            return
        make_backup(BACKUPS / f"tracker-{time.strftime('%Y%m%d')}.db")
        prune_backups()
        cset("notify_backup_date", today())

    @app.post("/api/backup/run")
    def backup_run():
        make_backup(BACKUPS / f"tracker-{time.strftime('%Y%m%d')}.db")
        prune_backups()
        return jsonify(ok=True)

    @app.get("/api/backup/download")
    def backup_download():
        name = request.args.get("name", "")
        if name:
            if not re.fullmatch(r"tracker-\d{8}\.db", name) or not (BACKUPS / name).exists():
                abort(404)
            return send_file(BACKUPS / name, as_attachment=True, download_name=name)
        tmp = BACKUPS / "_download.tmp.db"
        make_backup(tmp)
        data = tmp.read_bytes()
        tmp.unlink()
        return send_file(io.BytesIO(data), as_attachment=True, download_name=f"tracker-{time.strftime('%Y%m%d-%H%M')}.db",
                         mimetype="application/octet-stream")

    @app.get("/api/export")
    def export_json():
        slug = {r["id"]: r["slug"] for r in Q("select id,slug from profiles")}
        out = dict(format="couchlist-export", version=1, exported=now(),
                   profiles=[dict(slug=r["slug"], name=r["name"], hide_seen=r["hide_seen"], clean=r["clean"],
                                  digest=r["digest"], lang_order=r["lang_order"]) for r in Q("select * from profiles order by id")],
                   state=[dict(profile=slug.get(r["profile_id"]), kind=r["kind"], ext_id=r["ext_id"], status=r["status"],
                               ts=r["ts"], name=r["name"]) for r in Q(
                       "select s.*, i.name from state s left join items i on i.kind=s.kind and i.ext_id=s.ext_id")
                          if slug.get(r["profile_id"])],
                   watch=[dict(profile=slug.get(r["profile_id"]), q=r["q"], kind=r["kind"], year=r["year"], active=r["active"])
                          for r in Q("select * from watch") if slug.get(r["profile_id"])],
                   hidden=[dict(profile=slug.get(r["profile_id"]), kind=r["kind"], cat_id=r["cat_id"], cat_name=r["name"])
                           for r in Q("select h.*, c.name from hidden h left join cats c on c.kind=h.kind and c.cat_id=h.cat_id")
                           if slug.get(r["profile_id"])])
        out["extra"] = [dict(profile=slug.get(r["profile_id"]), kind=r["kind"], ext_id=r["ext_id"], status=r["status"])
                        for r in Q("select * from state_extra") if slug.get(r["profile_id"])]
        out["ratings"] = [dict(profile=slug.get(r["profile_id"]), kind=r["kind"], ext_id=r["ext_id"], stars=r["stars"])
                          for r in Q("select * from ratings") if slug.get(r["profile_id"])]
        out["playlists"] = [dict(profile=slug.get(l["profile_id"]), name=l["name"],
                                 smart=json.loads(l["smart"]) if l["smart"] else None,
                                 items=[[r["kind"], r["ext_id"]] for r in Q("select kind, ext_id from pl_item where list_id=?", l["id"])]
                                 if not l["src"] else [])
                            for l in Q("select * from pl_list order by id") if slug.get(l["profile_id"])]
        body = json.dumps(out, ensure_ascii=False, indent=1)
        return Response(body, mimetype="application/json", headers={
            "Content-Disposition": f"attachment; filename=iptv-export-{time.strftime('%Y%m%d')}.json"})

    @app.post("/api/import")
    def import_json():
        d = request.get_json(force=True, silent=True)
        if not isinstance(d, dict) or d.get("format") not in ("couchlist-export", "iptv-tracker-export"):
            return jsonify(ok=False, error="Geen geldig exportbestand"), 400
        cnt = dict(profielen=0, status=0, zoeklijst=0, verborgen=0)
        slug2id = {r["slug"]: r["id"] for r in Q("select id,slug from profiles")}
        for p in d.get("profiles") or []:
            s = core.slugify(str(p.get("slug") or ""))
            if s and s not in slug2id and str(p.get("name") or "").strip():
                slug2id[s] = core.X("insert into profiles(slug,name,hide_seen,clean,digest,lang_order) values(?,?,?,?,?,?)",
                                    s, str(p["name"]).strip()[:60], 1 if p.get("hide_seen") else 0, 1 if p.get("clean") else 0,
                                    1 if p.get("digest") else 0, p.get("lang_order") if isinstance(p.get("lang_order"), str) else '["NL"]').lastrowid
                cnt["profielen"] += 1
        con = core.db()
        for s in d.get("state") or []:
            pid = slug2id.get(s.get("profile"))
            if not pid or s.get("kind") not in ("vod", "series") or s.get("status") not in ("seen", "want", "ignore", "bezig"):
                continue
            ts = core.inum(s.get("ts"))
            cur = con.execute("select ts from state where profile_id=? and kind=? and ext_id=?", (pid, s["kind"], str(s.get("ext_id"))))
            row = cur.fetchone()
            if row is None or (row[0] or 0) < ts:
                con.execute("insert or replace into state values(?,?,?,?,?)", (pid, s["kind"], str(s["ext_id"]), s["status"], ts))
                cnt["status"] += 1
        known = {(r[0], r[1]) for r in con.execute("select kind,cat_id from cats")}
        byname = {(r[0], r[1]): r[2] for r in con.execute("select kind,name,cat_id from cats")}
        for h in d.get("hidden") or []:
            pid = slug2id.get(h.get("profile"))
            kind, cid = h.get("kind"), str(h.get("cat_id"))
            if not pid or kind not in ("vod", "series"):
                continue
            if (kind, cid) not in known:
                cid = byname.get((kind, h.get("cat_name")))
                if not cid:
                    continue
            if con.execute("insert or ignore into hidden values(?,?,?)", (pid, kind, cid)).rowcount:
                cnt["verborgen"] += 1
        for s in d.get("extra") or []:
            pid = slug2id.get(s.get("profile"))
            if pid and s.get("kind") in ("vod", "series") and s.get("status") in core.PRIO:
                con.execute("insert or ignore into state_extra values(?,?,?,?)", (pid, s["kind"], str(s.get("ext_id")), s["status"]))
        for r in d.get("ratings") or []:
            pid = slug2id.get(r.get("profile"))
            if pid and r.get("kind") in ("vod", "series") and 1 <= core.inum(r.get("stars")) <= 5:
                con.execute("insert or ignore into ratings values(?,?,?,?,?)",
                            (pid, r["kind"], str(r.get("ext_id")), core.inum(r.get("stars")), now()))
        for l in d.get("playlists") or []:
            pid, nm = slug2id.get(l.get("profile")), str(l.get("name") or "")[:40]
            if not pid or not nm:
                continue
            have = {r[0].lower() for r in con.execute("select name from pl_list where profile_id=?", (pid,))}
            if nm.lower() in have or len(have) >= 10:
                continue
            smart = json.dumps(l["smart"], ensure_ascii=False) if isinstance(l.get("smart"), dict) else None
            lid = con.execute("insert into pl_list(profile_id,name,created,smart) values(?,?,?,?)", (pid, nm, now(), smart)).lastrowid
            for k, e in l.get("items") or []:
                if k in ("vod", "series"):
                    con.execute("insert or ignore into pl_item values(?,?,?)", (lid, k, str(e)))
        con.commit()
        con.close()
        for w in d.get("watch") or []:
            pid = slug2id.get(w.get("profile"))
            q = str(w.get("q") or "").strip()
            if not pid or not core.norm(q):
                continue
            kind = w.get("kind") if w.get("kind") in ("vod", "series") else "all"
            year = re.sub(r"\D", "", str(w.get("year") or ""))[:4]
            if Q("select 1 from watch where profile_id=? and lower(q)=lower(?) and kind=? and year=?", pid, q, kind, year):
                continue
            wid = X("insert into watch(profile_id,q,kind,year,created,active) values(?,?,?,?,?,?)",
                    pid, q, kind, year, now(), 0 if w.get("active") == 0 else 1).lastrowid
            add_baseline(wid)
            cnt["zoeklijst"] += 1
        return jsonify(ok=True, **cnt)

    def add_baseline(wid):
        w = Q("select * from watch where id=?", wid)[0]
        con = core.db()
        con.executemany("insert or ignore into watch_hits values(?,?,?)", [(wid, r["id"], now()) for r in core.watch_matches(w)])
        con.commit()
        con.close()

    # ---------- haak ----------
    def after_sync():
        for fn in (check_changes, flush_queue, nightly_backup):
            try:
                fn()
            except Exception as e:  # noqa: BLE001
                print(f"[notify] {fn.__name__}: {type(e).__name__}", flush=True)

    core.EXT["after_sync"].append(after_sync)
