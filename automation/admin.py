"""Same-origin administration API. Serve behind HTTPS."""

import os, json, secrets, time
from urllib.parse import urlencode
import requests
from flask import Flask, abort, request, redirect, jsonify
import shield

app = Flask(__name__, static_folder=None)
app.config["MAX_CONTENT_LENGTH"] = 256000
API = "https://discord.com/api/v10"
COOKIE = "__Host-shield"
PAGE = "/pages/crimson-shield.html"


@app.after_request
def private(response):
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@app.before_request
def guard():
    if request.method == "POST" and (
        request.headers.get("Origin") != os.environ["SHIELD_ORIGIN"]
        or not request.is_json
    ):
        abort(403)


def callback_url():
    return os.environ["SHIELD_ORIGIN"] + "/shield/callback"


def cookie(response, value, ttl):
    response.set_cookie(
        COOKIE, value, max_age=ttl, secure=True, httponly=True, samesite="Lax"
    )
    return response


@app.get("/shield/login")
def login():
    state = secrets.token_urlsafe()
    query = urlencode(
        dict(
            client_id=os.environ["DISCORD_CLIENT_ID"],
            redirect_uri=callback_url(),
            response_type="code",
            scope="identify guilds.members.read",
            state=state,
        )
    )
    return cookie(
        redirect("https://discord.com/oauth2/authorize?" + query), "state-" + state, 600
    )


def member(token):
    guild = os.environ["DISCORD_GUILD_ID"]
    roles = set(os.environ["DISCORD_ROLE_IDS"].replace(",", " ").split())
    try:
        response = requests.get(
            f"{API}/users/@me/guilds/{guild}/member",
            headers={"Authorization": "Bearer " + token},
            timeout=8,
        )
        if response.status_code in (401, 403, 404):
            abort(403)
        response.raise_for_status()
        data = response.json()
        if not roles.intersection(data["roles"]):
            abort(403)
        return data["user"]["username"]
    except (requests.RequestException, KeyError, TypeError):
        abort(503)


@app.get("/shield/callback")
def callback():
    state = request.args.get("state", "")
    if (
        not state
        or not state.isascii()
        or not secrets.compare_digest("state-" + state, request.cookies.get(COOKIE, ""))
    ):
        abort(403)
    try:
        response = requests.post(
            API + "/oauth2/token",
            data=dict(
                client_id=os.environ["DISCORD_CLIENT_ID"],
                client_secret=os.environ["DISCORD_CLIENT_SECRET"],
                grant_type="authorization_code",
                code=request.args["code"],
                redirect_uri=callback_url(),
            ),
            timeout=8,
        )
        response.raise_for_status()
        token = response.json()["access_token"]
    except (requests.RequestException, KeyError):
        abort(403)
    member(token)
    sid = secrets.token_urlsafe()
    with shield.connect() as db, db:
        db.execute("DELETE FROM sessions WHERE expires<=?", (time.time(),))
        db.execute(
            "INSERT INTO sessions VALUES(?,?,?)", (sid, token, int(time.time()) + 3600)
        )
    return cookie(redirect(PAGE), sid, 3600)


@app.post("/shield/logout")
def logout():
    with shield.connect() as db, db:
        db.execute("DELETE FROM sessions WHERE id=?", (request.cookies.get(COOKIE),))
    return cookie(jsonify(ok=True), "", 0)


@app.route("/shield/data", methods=["GET", "POST"])
def settings():
    with shield.connect() as db, db:
        session = db.execute(
            "SELECT token FROM sessions WHERE id=? AND expires>?",
            (request.cookies.get(COOKIE), time.time()),
        ).fetchone()
        if not session:
            abort(401)
        user = member(session["token"])
        if request.method == "POST":
            try:
                data = request.json["data"]
                version = request.json["version"]
                if type(version) != int or not 0 <= version < 2**63:
                    raise ValueError
                shield.validate(data)
            except (ValueError, TypeError, KeyError, OverflowError) as exc:
                return (
                    jsonify(
                        error=(
                            str(exc)
                            if isinstance(exc, ValueError) and str(exc)
                            else "Check all required fields and dates."
                        )
                    ),
                    400,
                )
            if not db.execute(
                "UPDATE settings SET data=?,version=version+1 WHERE version=?",
                (json.dumps(data), version),
            ).rowcount:
                return (
                    jsonify(
                        error="Someone else saved changes. Reload before editing again."
                    ),
                    409,
                )
        version, raw = db.execute("SELECT version,data FROM settings").fetchone()
        history = [
            dict(r)
            for r in db.execute("SELECT * FROM history ORDER BY due DESC LIMIT 100")
        ]
        return jsonify(
            user=user,
            fields=shield.FIELDS,
            version=version,
            data=json.loads(raw),
            history=history,
            active=shield.active(),
        )
