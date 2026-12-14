"""Mock-provider met live-tv en XMLTV, bovenop tools/mock_xtream.py (dat bestand blijft ongewijzigd).
Gebruik: python tools/mock_live.py [poort]
Extra: /ext_epg.xml.gz (externe XMLTV, gzip)  /_livehits (aantal live-aanvragen per kanaal)  /_busy?v=1 (uit mock_xtream)
Kanaal 5003 geeft 404 (dood); kanaal 60000001 heeft een te groot id (moet worden overgeslagen)."""
import gzip
import os
import sys
import time

from flask import Response, request

sys.path.insert(0, os.path.dirname(__file__))
import mock_xtream as mx  # noqa: E402

LCATS = [{"category_id": "201", "category_name": "NL| Algemeen"}, {"category_id": "202", "category_name": "NL| Sport"},
         {"category_id": "203", "category_name": "UK| News"}, {"category_id": "204", "category_name": "DE| Allgemein"}]
LIVE = [
    (5001, "NL| NPO 1 FHD", "201", "NPO1.nl"),
    (5002, "|NL| RTL 4 ᴴᴰ", "201", ""),
    (5003, "NL: SBS 6", "201", ""),
    (5004, "##### NL SPORT #####", "202", ""),
    (5005, "NL| Ziggo Sport HD", "202", "ZiggoSport.nl"),
    (5006, "UK| BBC One HD", "203", "BBCOne.uk"),
    (5007, "DE| ZDF", "204", ""),
    (5008, "NL| Zonder Categorie", "999", ""),
    (60000001, "NL| Te Groot", "201", ""),
]
hits = {}
NOW = int(time.time())


def fmt(t):
    return time.strftime("%Y%m%d%H%M%S +0000", time.gmtime(t))


def xml(chans):
    out = ['<?xml version="1.0" encoding="UTF-8"?>\n<tv>']
    for xid, dn in chans:
        out.append(f'<channel id="{xid}"><display-name>{dn}</display-name></channel>')
    start = (NOW // 1800) * 1800 - 2 * 86400
    for xid, dn in chans:
        for k in range(7 * 48):  # 7 dagen, half uur
            s = start + k * 1800
            out.append(f'<programme start="{fmt(s)}" stop="{fmt(s + 1800)}" channel="{xid}">'
                       f'<title>{dn} programma {k}</title><desc>Beschrijving &amp; meer</desc></programme>')
    out.append("</tv>")
    return "\n".join(out).encode()


orig_api = mx.app.view_functions["api"]


def api2():
    a = request.args.get("action")
    if request.args.get("username") == "u" and request.args.get("password") == "p":
        if a == "get_live_categories":
            return mx.jsonify(LCATS)
        if a == "get_live_streams":
            return mx.jsonify([{"num": i, "name": n, "stream_type": "live", "stream_id": sid, "stream_icon": "",
                                "epg_channel_id": e, "category_id": c} for i, (sid, n, c, e) in enumerate(LIVE, 1)])
    return orig_api()


mx.app.view_functions["api"] = api2


@mx.app.get("/xmltv.php")
def xmltv():
    if request.args.get("username") != "u" or request.args.get("password") != "p":
        return Response("nee", 401)
    # NPO1 via epg-id, RTL4 en SBS6 via naam, BBC via epg-id; ZDF ontbreekt (komt uit de externe EPG)
    return Response(xml([("NPO1.nl", "NPO 1"), ("rtl4", "RTL 4 HD"), ("SBS6.nl", "SBS6"), ("BBCOne.uk", "BBC One"),
                         ("Onbekend.nl", "Onbekend")]), mimetype="application/xml")


@mx.app.get("/ext_epg.xml.gz")
def ext_epg():
    return Response(gzip.compress(xml([("zdf.de", "ZDF HD"), ("NPO1.nl", "NPO 1 extern")])), mimetype="application/octet-stream")


@mx.app.route("/live/<u>/<p>/<f>", methods=["GET", "HEAD"])
def live(u, p, f):
    sid = f.split(".")[0]
    hits[sid] = hits.get(sid, 0) + 1
    if sid == "5003":
        return Response("weg", 404)
    return Response("stream", 200)


@mx.app.get("/_livehits")
def livehits():
    return mx.jsonify(hits)


if __name__ == "__main__":
    mx.app.run(port=int(sys.argv[1]) if len(sys.argv) > 1 else 9114)
