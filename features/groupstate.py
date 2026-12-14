"""Gedeelde status per titel: 'gezien', 'mijn lijst' en 'negeren' gelden voor alle versies (taal/kwaliteit) van dezelfde titel.

Gebruikt de groepering van de versions-module (versions_item.group_key). Zonder die module doet dit niets.
"""
import time

SHARED = ("seen", "want", "ignore")
C = None


def _siblings(con, kind, ext):
    r = con.execute("select v.group_key from items i join versions_item v on v.item_id=i.id "
                    "where i.kind=? and i.ext_id=? limit 1", (kind, ext)).fetchone()
    if not r or not r[0]:
        return []
    return [x[0] for x in con.execute(
        "select i.ext_id from items i join versions_item v on v.item_id=i.id "
        "where v.group_key=? and i.kind=? and i.ext_id<>?", (r[0], kind, ext))]


def on_state(p, kind, ext, st):
    if kind not in ("vod", "series"):
        return
    con = C.db()
    try:
        sib = _siblings(con, kind, ext)
        now = int(time.time())
        for s in sib:
            if st in SHARED:
                con.execute("insert or replace into state values(?,?,?,?,?)", (p["id"], kind, s, st, now))
            elif st is None:
                con.execute("delete from state where profile_id=? and kind=? and ext_id=? and status in ('seen','want','ignore')",
                            (p["id"], kind, s))
        con.commit()
    finally:
        con.close()


def backfill():
    """Zet bestaande 'gezien'-statussen door naar alle versies (eenmalig + na elke sync)."""
    con = C.db()
    try:
        con.execute("""insert or ignore into state(profile_id,kind,ext_id,status,ts)
          select s.profile_id, s.kind, j.ext_id, 'seen', s.ts
          from state s join items i on i.kind=s.kind and i.ext_id=s.ext_id
          join versions_item v on v.item_id=i.id
          join versions_item v2 on v2.group_key=v.group_key and v2.item_id<>v.item_id
          join items j on j.id=v2.item_id and j.kind=s.kind
          where s.status='seen' and s.kind in ('vod','series') and v.group_key is not null""")
        con.commit()
    finally:
        con.close()


def register(core):
    global C
    C = core
    core.EXT["state"].append(on_state)
    core.EXT["after_sync"].append(backfill)
    try:
        backfill()
    except Exception:  # noqa: BLE001  (versions-tabel kan nog ontbreken)
        pass
