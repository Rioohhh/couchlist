"""Nep-Trakt voor tests. Gebruik: python mock_trakt.py [poort]
Beheer: /_approve (device-code goedkeuren)  /_state (dump)  /_cfg?expires=100  /_rl?n=1 (volgende n verzoeken 429)
/_seed?kind=movie&tmdb=5&show_eps=1-1,1-2 (kijkgeschiedenis)  /_wl?kind=movie&tmdb=7&title=X&year=2020"""
import sys
import time

from flask import Flask, jsonify, request

app = Flask(__name__)
S = dict(approved=False, expires=7776000, rl=0, refreshes=0, tokens=0, calls=[],
         movies=set(), shows={}, wl=[], added=[], removed=[])


def auth():
    if request.headers.get("trakt-api-version") != "2" or not request.headers.get("trakt-api-key"):
        return jsonify(error="headers"), 403
    if request.headers.get("Authorization", "").split(" ")[-1] not in ("ACC",) and not request.headers.get("Authorization", "").startswith("Bearer ACC"):
        return jsonify(error="auth"), 401
    return None


@app.before_request
def pre():
    S["calls"].append((request.method, request.path, time.time()))
    if S["rl"] > 0 and not request.path.startswith("/_"):
        S["rl"] -= 1
        r = jsonify(error="rate")
        r.status_code = 429
        r.headers["Retry-After"] = "1"
        return r
    if request.path.startswith(("/sync", "/users")):
        return auth()


def tok():
    S["tokens"] += 1
    return jsonify(access_token="ACC" + str(S["tokens"]), refresh_token="REF" + str(S["tokens"]), expires_in=S["expires"],
                   created_at=int(time.time()), token_type="bearer")


@app.post("/oauth/device/code")
def dcode():
    return jsonify(device_code="DEV", user_code="ABCD1234", verification_url="https://trakt.tv/activate", expires_in=600, interval=1)


@app.post("/oauth/device/token")
def dtoken():
    if not S["approved"]:
        return jsonify(), 400
    return tok()


@app.post("/oauth/token")
def refresh():
    S["refreshes"] += 1
    return tok()


@app.post("/oauth/revoke")
def revoke():
    return jsonify()


@app.get("/users/settings")
def settings():
    return jsonify(user=dict(username="testgebruiker"))


@app.get("/sync/last_activities")
def acts():
    n = str(len(S["movies"])) + "-" + str(sum(len(v) for v in S["shows"].values()))
    return jsonify(movies=dict(watched_at="m" + n, watchlisted_at="wl" + str(len(S["wl"]))),
                   episodes=dict(watched_at="e" + n), shows=dict(watchlisted_at="wl" + str(len(S["wl"]))))


@app.get("/sync/watched/movies")
def wm():
    return jsonify([dict(plays=1, movie=dict(title="m", ids=dict(tmdb=t))) for t in sorted(S["movies"])])


@app.get("/sync/watched/shows")
def ws():
    out = []
    for t, eps in S["shows"].items():
        seasons = {}
        for s, e in sorted(eps):
            seasons.setdefault(s, []).append(dict(number=e, plays=1))
        out.append(dict(show=dict(title="s", ids=dict(tmdb=t)), seasons=[dict(number=s, episodes=e) for s, e in seasons.items()]))
    return jsonify(out)


@app.get("/sync/watchlist/<kind>")
def wlist(kind):
    typ = "movie" if kind == "movies" else "show"
    return jsonify([{"type": typ, typ: dict(title=w["title"], year=w["year"], ids=dict(tmdb=w["tmdb"]))}
                    for w in S["wl"] if w["kind"] == typ])


@app.post("/sync/history")
def hist():
    d = request.get_json(force=True)
    S["added"].append(d)
    for m in d.get("movies", []):
        S["movies"].add(m["ids"]["tmdb"])
    nf_m = [m for m in d.get("movies", []) if m["ids"]["tmdb"] == 999999]
    for s in d.get("shows", []):
        for se in s["seasons"]:
            for e in se["episodes"]:
                S["shows"].setdefault(s["ids"]["tmdb"], set()).add((se["number"], e["number"]))
    return jsonify(added=dict(movies=len(d.get("movies", [])), episodes=0), not_found=dict(movies=nf_m, shows=[]))


@app.post("/sync/history/remove")
def hremove():
    d = request.get_json(force=True)
    S["removed"].append(d)
    for m in d.get("movies", []):
        S["movies"].discard(m["ids"]["tmdb"])
    for s in d.get("shows", []):
        for se in s["seasons"]:
            for e in se["episodes"]:
                S["shows"].get(s["ids"]["tmdb"], set()).discard((se["number"], e["number"]))
    return jsonify(deleted=dict(movies=0, episodes=0))


@app.get("/_approve")
def approve():
    S["approved"] = True
    return "ok"


@app.get("/_cfg")
def cfg():
    S["expires"] = int(request.args.get("expires", S["expires"]))
    return "ok"


@app.get("/_rl")
def rl():
    S["rl"] = int(request.args.get("n", 1))
    return "ok"


@app.get("/_seed")
def seed():
    a = request.args
    if a.get("kind") == "movie":
        S["movies"].add(int(a["tmdb"]))
    else:
        for x in a.get("show_eps", "").split(","):
            s, e = x.split("-")
            S["shows"].setdefault(int(a["tmdb"]), set()).add((int(s), int(e)))
    return "ok"


@app.get("/_wl")
def wl():
    a = request.args
    S["wl"].append(dict(kind=a["kind"], tmdb=int(a["tmdb"]), title=a.get("title", "T"), year=int(a.get("year", 2020))))
    return "ok"


@app.get("/_state")
def state():
    return jsonify(movies=sorted(S["movies"]), shows={str(k): sorted(v) for k, v in S["shows"].items()}, added=S["added"],
                   removed=S["removed"], refreshes=S["refreshes"], calls=len(S["calls"]),
                   gaps=[round(b[2] - a[2], 2) for a, b in zip(S["calls"], S["calls"][1:]) if not b[1].startswith("/_") and not a[1].startswith("/_")])


if __name__ == "__main__":
    app.run(port=int(sys.argv[1]) if len(sys.argv) > 1 else 9120, threaded=True)
