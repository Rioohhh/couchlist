"""Nagebootste Xtream-provider voor tests. Gebruik: python mock_xtream.py [poort]
Extra: /_add?n=5  /_remove?n=3  /_touch (serie krijgt nieuwe aflevering)  /_busy?v=1 (verbinding in gebruik)"""
import random
import sys
import time

from flask import Flask, jsonify, request

app = Flask(__name__)
random.seed(7)
NOW = int(time.time())
VCATS = [{"category_id": str(i), "category_name": n} for i, n in
         enumerate(["NL| Actie", "NL| Drama", "EN| Comedy", "EN| Sci-Fi", "NL| Kids", "XXX Test"], 1)]
SCATS = [{"category_id": str(100 + i), "category_name": n} for i, n in enumerate(["NL| Series", "EN| Series"], 1)]
state = {"vod": [], "series": [], "busy": 0, "next": 1}


def add_vod(n, when):
    for _ in range(n):
        i = state["next"]
        state["next"] += 1
        state["vod"].append({"stream_id": i, "name": f"{random.choice(['NL','EN'])}| Film {i} ({random.randint(1995, 2026)})",
                             "category_id": str(random.randint(1, 6)), "added": str(when - random.randint(0, 20) * 86400),
                             "rating": str(round(random.uniform(3, 9.5), 1)), "stream_icon": "",
                             "container_extension": "mkv"})


def add_series(n):
    for _ in range(n):
        i = state["next"]
        state["next"] += 1
        state["series"].append({"series_id": i, "name": f"Serie {i}", "category_id": str(random.choice([101, 102])),
                                "cover": "", "rating": str(round(random.uniform(4, 9), 1)), "last_modified": str(NOW - 86400 * 30),
                                "releaseDate": "2021-01-01", "eps": 6})


add_vod(300, NOW)
add_series(40)


@app.get("/player_api.php")
def api():
    a = request.args.get("action")
    if request.args.get("username") != "u" or request.args.get("password") != "p":
        return jsonify({"user_info": {"auth": 0}})
    if not a:
        return jsonify({"user_info": {"auth": 1, "status": "Active", "exp_date": str(NOW + 90 * 86400),
                                      "max_connections": "1", "active_cons": str(state["busy"])}})
    if a == "get_vod_categories":
        return jsonify(VCATS)
    if a == "get_series_categories":
        return jsonify(SCATS)
    if a == "get_vod_streams":
        return jsonify(state["vod"])
    if a == "get_series":
        return jsonify([{k: v for k, v in s.items() if k != "eps"} for s in state["series"]])
    if a == "get_vod_info":
        return jsonify({"info": {"plot": "Een testfilm.", "genre": "Actie", "duration": "01:45:00", "cast": "A, B"},
                        "movie_data": {}})
    if a == "get_series_info":
        sid = int(request.args["series_id"])
        s = next(x for x in state["series"] if x["series_id"] == sid)
        eps = {"1": [{"id": str(sid * 1000 + e), "episode_num": e, "title": f"Aflevering {e}", "season": 1,
                      "container_extension": "mkv"} for e in range(1, s["eps"] + 1)]}
        return jsonify({"info": {"plot": "Een testserie.", "genre": "Drama"}, "episodes": eps, "seasons": []})
    return jsonify([])


@app.get("/_add")
def _add():
    add_vod(int(request.args.get("n", 5)), int(time.time()))
    return "ok"


@app.get("/_remove")
def _remove():
    for _ in range(int(request.args.get("n", 3))):
        state["vod"].pop(random.randrange(len(state["vod"])))
    return "ok"


@app.get("/_touch")
def _touch():
    s = state["series"][0]
    s["eps"] += 1
    s["last_modified"] = str(int(time.time()))
    return "ok"


@app.get("/_busy")
def _busy():
    state["busy"] = int(request.args.get("v", 1))
    return "ok"


@app.get("/<seg>/<u>/<p>/<f>")
def stream(seg, u, p, f):
    return f"stream {seg} {f}"


if __name__ == "__main__":
    app.run(port=int(sys.argv[1]) if len(sys.argv) > 1 else 9100)
