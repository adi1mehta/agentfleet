"""The fleet log: one SQLite file that every session's hooks write and the bridge reads."""
import hashlib
import json
import os
import re
import sqlite3
import time

BLOCKING_KINDS = ("question", "picker", "permission")
SCHEMA = """
CREATE TABLE IF NOT EXISTS ships (
    session_id TEXT PRIMARY KEY,
    runtime TEXT NOT NULL DEFAULT 'claude',
    name TEXT,
    cwd TEXT,
    repo TEXT,
    status TEXT NOT NULL DEFAULT 'idle',
    mission TEXT,
    updated_at REAL NOT NULL,
    left_at REAL
);
CREATE TABLE IF NOT EXISTS entries (
    id INTEGER PRIMARY KEY,
    session_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    text TEXT NOT NULL,
    options TEXT,
    url TEXT,
    request_key TEXT,
    created_at REAL NOT NULL,
    resolved_at REAL
);
"""


def find_fleet_home():
    return os.environ.get("AGENTFLEET_HOME") or os.path.expanduser("~/.agentfleet")


def open_log():
    home = find_fleet_home()
    os.makedirs(home, exist_ok=True)
    os.chmod(home, 0o700)
    db = sqlite3.connect(os.path.join(home, "fleet.db"), timeout=5)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript(SCHEMA)
    if "request_key" not in {row["name"] for row in db.execute("PRAGMA table_info(entries)")}:
        try:
            db.execute("ALTER TABLE entries ADD COLUMN request_key TEXT")
        except sqlite3.OperationalError as error:
            if "duplicate column" not in str(error):
                raise
    return db


def make_request_key(session_id, tool_name, tool_input):
    request = json.dumps([session_id, tool_name, tool_input], sort_keys=True)
    return hashlib.sha256(request.encode()).hexdigest()[:32]


def name_repo(cwd):
    path = cwd.split("/.claude/worktrees/")[0].rstrip("/")
    name = os.path.basename(path)
    return os.path.basename(os.path.dirname(path)) if name == "main" else name


def save_ship(db, session_id, cwd=None, **fields):
    now = time.time()
    db.execute(
        "INSERT INTO ships (session_id, updated_at) VALUES (?, ?) ON CONFLICT(session_id) DO NOTHING",
        (session_id, now),
    )
    if cwd:
        fields.update(cwd=cwd, repo=name_repo(cwd))
    fields["updated_at"] = now
    assignments = ", ".join(f"{column} = ?" for column in fields)
    db.execute(f"UPDATE ships SET {assignments} WHERE session_id = ?", (*fields.values(), session_id))


def add_entry(db, session_id, kind, text, options=None, url=None, request_key=None):
    db.execute(
        "INSERT INTO entries (session_id, kind, text, options, url, request_key, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (session_id, kind, text, json.dumps(options) if options is not None else None, url, request_key, time.time()),
    )


def find_pull_request_mention(url, text):
    repo, number = url.split("/")[-3], url.split("/")[-1]
    return re.search(
        rf"{re.escape(url)}(?!\d)|(?<![\w/-]){re.escape(repo)}#{number}\b|(?<![\w#/-])#{number}\b", text
    )


def save_report(db, session_id, text):
    open_pull_requests = db.execute(
        "SELECT id, url FROM entries WHERE session_id = ? AND kind = 'pr' AND resolved_at IS NULL ORDER BY id",
        (session_id,),
    ).fetchall()
    named = next((row["id"] for row in open_pull_requests if find_pull_request_mention(row["url"], text)), None)
    if named:
        db.execute("UPDATE entries SET text = ? WHERE id = ?", (text, named))
    else:
        add_entry(db, session_id, "report", text)


def resolve_entries(db, session_id, kinds):
    marks = ", ".join("?" for _ in kinds)
    db.execute(
        f"UPDATE entries SET resolved_at = ? WHERE session_id = ? AND kind IN ({marks}) AND resolved_at IS NULL",
        (time.time(), session_id, *kinds),
    )


def resolve_unkeyed_entries(db, session_id, kinds):
    marks = ", ".join("?" for _ in kinds)
    db.execute(
        f"UPDATE entries SET resolved_at = ? WHERE session_id = ? AND kind IN ({marks}) AND request_key IS NULL"
        " AND resolved_at IS NULL",
        (time.time(), session_id, *kinds),
    )


def count_open_entries(db, session_id, kinds):
    marks = ", ".join("?" for _ in kinds)
    return db.execute(
        f"SELECT COUNT(*) FROM entries WHERE session_id = ? AND kind IN ({marks}) AND resolved_at IS NULL",
        (session_id, *kinds),
    ).fetchone()[0]


def check_entry_open(db, entry_id):
    row = db.execute("SELECT resolved_at FROM entries WHERE id = ?", (entry_id,)).fetchone()
    return row is not None and row["resolved_at"] is None


def resolve_entry(db, entry_id):
    cursor = db.execute("UPDATE entries SET resolved_at = ? WHERE id = ? AND resolved_at IS NULL", (time.time(), entry_id))
    return cursor.rowcount > 0


def resolve_request(db, request_key):
    db.execute("UPDATE entries SET resolved_at = ? WHERE request_key = ? AND resolved_at IS NULL", (time.time(), request_key))


def resolve_reports(db, through_id):
    db.execute(
        "UPDATE entries SET resolved_at = ? WHERE kind = 'report' AND id <= ? AND resolved_at IS NULL",
        (time.time(), through_id),
    )


def mark_ship_left(db, session_id):
    save_ship(db, session_id, status="left", left_at=time.time())
    resolve_entries(db, session_id, (*BLOCKING_KINDS, "report"))


def choose_state(ship, kinds):
    if kinds & set(BLOCKING_KINDS):
        return "asks"
    if ship["status"] == "working":
        return "working"
    if "pr" in kinds:
        return "asks"
    if "report" in kinds:
        return "report"
    return "idle"


def read_fleet(db):
    names = {row["session_id"]: row for row in db.execute("SELECT session_id, name, repo FROM ships")}
    entries = [dict(row) for row in db.execute("SELECT * FROM entries WHERE resolved_at IS NULL ORDER BY created_at")]
    for entry in entries:
        ship = names.get(entry["session_id"])
        entry["ship"] = (ship["name"] if ship else None) or entry["session_id"][:8]
        entry["repo"] = ship["repo"] if ship else None
        entry["options"] = json.loads(entry["options"]) if entry["options"] else None

    ships = []
    for row in db.execute("SELECT * FROM ships WHERE status != 'left' ORDER BY repo, name"):
        ship = dict(row)
        ship["name"] = ship["name"] or ship["session_id"][:8]
        ship["state"] = choose_state(ship, {e["kind"] for e in entries if e["session_id"] == ship["session_id"]})
        ships.append(ship)

    planets = {}
    for ship in ships:
        planets.setdefault(ship["repo"] or "unknown", []).append(ship["session_id"])
    hails = [entry for entry in entries if entry["kind"] != "report"]
    reports = sorted((entry for entry in entries if entry["kind"] == "report"), key=lambda e: -e["created_at"])
    return {
        "planets": [{"repo": repo, "ships": members} for repo, members in planets.items()],
        "ships": ships,
        "hails": hails,
        "reports": reports,
        "counts": {
            "ships": len(ships),
            "hails": len(hails),
            "reports": len(reports),
            "idle": sum(1 for ship in ships if ship["state"] == "idle"),
        },
    }
