"""Crimson Shield storage, scheduling and Discord messages."""

import json, os, sqlite3
from datetime import datetime, timedelta, date
from contextlib import closing
import discord_posts as posts

# Field definitions are shared with the editor. A trailing ? means optional.
DAY = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
CHANNEL = ["games", "council", "events"]
FIELDS = {
    "games": dict(
        title="text",
        dm="text",
        day=DAY,
        time="time",
        end="time?",
        resume="date?",
        cancel="date?",
        notes="textarea?",
    ),
    "rotation": dict(
        title="text",
        dm="text",
        time="time",
        anchor="date",
        cancel="date?",
        interval_days="number",
    ),
    "community": dict(play_by_post="textarea?", council_description="textarea"),
    "events": dict(
        title="text",
        message="textarea",
        start="datetime-local",
        announce="datetime-local?",
        reminder_minutes="number?",
        channel=CHANNEL,
        enabled="checkbox",
    ),
    "rules": dict(
        kind=["games", "council", "custom"],
        title="text?",
        message="textarea?",
        channel=CHANNEL,
        start="datetime-local",
        weekly="checkbox",
        enabled="checkbox",
    ),
}


def initial():
    data = posts.load_community()
    games = data.pop("games")
    for g in games:
        g.update(day=DAY[g["day"]])
        if "notes" in g:
            g["notes"] = "\n".join(g["notes"])
    rotation = data.pop("rotation")
    data["play_by_post"] = "\n".join(data["play_by_post"])
    return dict(
        games=games,
        rotation=[rotation],
        community=[data],
        events=[],
        rules=[
            dict(
                id=k,
                kind=k,
                channel=k,
                start=f"2026-01-0{i}T03:00",
                weekly=True,
                enabled=False,
            )
            for i, k in enumerate(CHANNEL[:2], 4)
        ],
    )


def connect():
    db = sqlite3.connect(os.environ["SHIELD_DB"], timeout=10)
    db.row_factory = sqlite3.Row
    with db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS settings(version INTEGER, data TEXT);
        CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY, token TEXT, expires INTEGER);
        CREATE TABLE IF NOT EXISTS history(slot TEXT PRIMARY KEY, due INTEGER, label TEXT, channel TEXT, result TEXT);
        """)
        db.execute(
            "INSERT OR IGNORE INTO settings(rowid,version,data) VALUES(1,0,?)",
            (json.dumps(initial()),),
        )
    return closing(db)


def stamp(value):
    local = datetime.strptime(value, "%Y-%m-%dT%H:%M").replace(tzinfo=posts.CENTRAL)
    if datetime.fromtimestamp(local.timestamp(), posts.CENTRAL) != local:
        raise ValueError(
            "Choose an existing Central time outside the daylight saving gap."
        )
    return int(local.timestamp())


def validate(data):
    if not isinstance(data, dict) or data.keys() != FIELDS.keys():
        raise ValueError
    ids = set()
    for section, fields in FIELDS.items():
        rows = data[section]
        if not isinstance(rows, list) or (
            section in ("rotation", "community") and len(rows) != 1
        ):
            raise ValueError
        for row in rows:
            if not isinstance(row, dict) or row.keys() - fields.keys() - {"id"}:
                raise ValueError
            if section in ("events", "rules") and (
                not isinstance(row.get("id"), str) or not row["id"]
            ):
                raise ValueError
            if section in ("events", "rules"):
                if row["id"] in ids:
                    raise ValueError("Duplicate automation ID")
                ids.add(row["id"])
            for key, kind in fields.items():
                v = row.get(key)
                if isinstance(kind, list):
                    if v not in kind:
                        raise ValueError
                    continue
                if kind.endswith("?") and key not in row:
                    continue
                kind = kind.rstrip("?")
                if kind == "checkbox":
                    if type(v) != bool:
                        raise ValueError
                elif kind == "number":
                    if type(v) != int or not 1 <= v <= 525600:
                        raise ValueError
                else:
                    if not isinstance(v, str) or not v.strip() or len(v) > 4096:
                        raise ValueError
                    if kind == "date":
                        date.fromisoformat(v)
                    if kind == "time":
                        datetime.strptime(v, "%H:%M")
                    if kind == "datetime-local":
                        stamp(v)
            if (
                section == "games"
                and row.get("cancel")
                and (date.fromisoformat(row["cancel"]).weekday() + 1) % 7
                != DAY.index(row["day"])
            ):
                raise ValueError("Cancellation date must match the game weekday.")
            if section == "rotation" and (
                date.fromisoformat(row["anchor"]).weekday() != 5
                or row["interval_days"] % 7
                or row["interval_days"] > 364
            ):
                raise ValueError(
                    "Use a Saturday anchor and an interval of 7–364 days in whole weeks."
                )
            if section == "events":
                if not row.get("announce") and not row.get("reminder_minutes"):
                    raise ValueError("Set an announcement or reminder.")
                if row.get("announce") and stamp(row["announce"]) > stamp(row["start"]):
                    raise ValueError("Announcement must precede the event.")
            if (
                section == "rules"
                and row["kind"] == "custom"
                and not (row.get("title") and row.get("message"))
            ):
                raise ValueError("Custom messages require a title and body.")
    for kind in CHANNEL[:2]:
        payload(data, dict(kind=kind), date.today())
    for row in data["events"] + data["rules"]:
        payload(data, row, date.today(), True)


def payload(data, row, day, reminder=False):
    kind = row.get("kind")
    info = data["community"][0]
    if kind == "games":
        games = [
            dict(g, day=DAY.index(g["day"]), notes=g.get("notes", "").splitlines())
            for g in data["games"]
        ]
        result = posts.game_payload(
            day,
            dict(
                games=sorted(games, key=lambda g: (g["day"], g["time"])),
                rotation=data["rotation"][0],
                play_by_post=info.get("play_by_post", "").splitlines(),
            ),
        )
    elif kind == "council":
        result = posts.base_payload("Meet the Council", info["council_description"])
    elif kind == "custom":
        result = posts.base_payload(row["title"], row["message"])
    else:
        result = posts.base_payload(
            ("Reminder • " if reminder else "") + row["title"],
            f"<t:{stamp(row['start'])}:F>\n" + row["message"],
        )
    embed = result["embeds"][0]
    for key, limit in [("title", 256), ("description", 4096)]:
        if len(embed[key].encode("utf-16-le")) > 2 * limit:
            raise ValueError(f"Discord {key} exceeds {limit} characters.")
    return result


def jobs(data, now):
    today = datetime.fromtimestamp(now, posts.CENTRAL).date()
    for row in data["rules"]:
        if not row["enabled"]:
            continue
        start = row["start"]
        if row["weekly"]:
            first = date.fromisoformat(start[:10])
            if first > today:
                continue
            start = (
                today - timedelta(days=(today - first).days % 7)
            ).isoformat() + start[10:]
        try:
            due = stamp(start)
        except ValueError:
            continue  # nonexistent spring-forward occurrence
        yield due, row, False
    for row in data["events"]:
        if not row["enabled"]:
            continue
        if row.get("announce"):
            yield stamp(row["announce"]), row, False
        if row.get("reminder_minutes"):
            yield stamp(row["start"]) - 60 * row["reminder_minutes"], row, True


def active():
    return os.getenv("SHIELD_POSTING_ENABLED") == "true"


def tick(now):
    if not active():
        return
    with connect() as db:
        while True:
            with db:
                db.execute("BEGIN IMMEDIATE")
                data = json.loads(db.execute("SELECT data FROM settings").fetchone()[0])
                for due, row, reminder in jobs(data, now):
                    if not 0 <= now - due < 900:
                        continue
                    channel = row["channel"]
                    body = payload(
                        data,
                        row,
                        datetime.fromtimestamp(due, posts.CENTRAL).date(),
                        reminder,
                    )
                    label = body["embeds"][0]["title"]
                    slot = json.dumps([due, row["id"], reminder])
                    if db.execute(
                        "INSERT OR IGNORE INTO history VALUES(?,?,?,?,'Unconfirmed')",
                        (slot, due, label, channel),
                    ).rowcount:
                        break
                else:
                    return
            # Commit the claim before network I/O. Never resend ambiguous failures.
            try:
                result = "Sent • " + str(
                    posts.send(
                        body, os.getenv("DISCORD_" + channel.upper() + "_WEBHOOK", "")
                    )
                )
            except Exception:
                result = "Failed or unconfirmed • check channel and webhook"
            with db:
                db.execute("UPDATE history SET result=? WHERE slot=?", (result, slot))


if __name__ == "__main__":
    import time as clock

    tick(int(clock.time()))
