"""The fleet log: one SQLite file that every session's hooks write and the bridge reads."""
import hashlib
import json
import os
import re
import sqlite3
import time

BLOCKING_KINDS = ("question", "picker", "permission")
SHIP_STATES = ("hailing", "docking", "reporting", "underway", "standing_by")
ADDED_COLUMNS = (("entries", "request_key", "TEXT"), ("ships", "status_since", "REAL"), ("ships", "in_turn", "INTEGER"))
SCHEMA = """
CREATE TABLE IF NOT EXISTS ships (
    session_id TEXT PRIMARY KEY,
    runtime TEXT NOT NULL DEFAULT 'claude',
    name TEXT,
    cwd TEXT,
    repo TEXT,
    status TEXT NOT NULL DEFAULT 'idle',
    status_since REAL,
    in_turn INTEGER,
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
    for table, column, column_type in ADDED_COLUMNS:
        if column in {row["name"] for row in db.execute(f"PRAGMA table_info({table})")}:
            continue
        try:
            db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {column_type}")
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
    assignments, values = ", ".join(f"{column} = ?" for column in fields), [*fields.values()]
    if "status" in fields:
        assignments += ", status_since = CASE WHEN status = ? AND status_since IS NOT NULL THEN status_since ELSE ? END"
        values += [fields["status"], now]
    db.execute(f"UPDATE ships SET {assignments} WHERE session_id = ?", (*values, session_id))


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


def mark_report_read(db, session_id, through_id):
    db.execute(
        "UPDATE entries SET resolved_at = ? WHERE session_id = ? AND kind = 'report' AND id <= ? AND resolved_at IS NULL",
        (time.time(), session_id, through_id),
    )


def save_title(db, entry_id, title):
    db.execute("UPDATE entries SET text = ? WHERE id = ?", (title, entry_id))


def close_pull_request(db, pull_request):
    """Clear a merged or closed pull request, with its ship's report if that names it."""
    resolve_entry(db, pull_request["id"])
    for report in db.execute(
        "SELECT id, text FROM entries WHERE session_id = ? AND kind = 'report' AND resolved_at IS NULL", (pull_request["session_id"],)
    ).fetchall():
        if find_pull_request_mention(pull_request["url"], report["text"]):
            resolve_entry(db, report["id"])


def mark_ship_left(db, session_id):
    save_ship(db, session_id, status="left", left_at=time.time())
    resolve_entries(db, session_id, (*BLOCKING_KINDS, "report"))


def choose_state(ship, hails, pull_requests, report):
    if hails:
        return "hailing"
    working = ship["status"] == "working"
    # Claude Code also calls a session busy while a background task outlasts its turn.
    if working and ship["in_turn"] != 0:
        return "underway"
    if pull_requests:
        return "docking"
    if report and report["unread"]:
        return "reporting"
    return "underway" if working else "standing_by"


def read_first_line(text):
    return next((line.strip() for line in (text or "").splitlines() if line.strip()), "")


def strip_markdown(line):
    line = re.sub(r"\[([^\]]+)\]\([^)\s]+\)", r"\1", line)
    return re.sub(r"^(?:#{1,6}|[>*-])\s+|\*\*|`", "", line)


def describe_ship(ship, hails, pull_requests, report):
    state = choose_state(ship, hails, pull_requests, report)
    since, line = ship["status_since"], strip_markdown(read_first_line(ship["mission"]))
    if state == "hailing":
        since, line = hails[0]["created_at"], read_first_line(hails[0]["text"])
        if hails[0]["kind"] != "permission":
            line = strip_markdown(line)
    elif state == "docking":
        since, numbers = pull_requests[0]["created_at"], [entry["url"].rsplit("/", 1)[1] for entry in pull_requests]
        title = pull_requests[0]["text"]
        line = f"{len(numbers)} pull requests: {', '.join(numbers)}" if len(numbers) > 1 else f"PR {numbers[0]}" + (f": {title}" if title else "")
    elif report and state in ("reporting", "standing_by"):
        since, line = report["created_at"] if state == "reporting" else since, strip_markdown(read_first_line(report["text"]))
    return {
        "session_id": ship["session_id"], "name": ship["name"] or ship["session_id"][:8], "repo": ship["repo"] or "unknown",
        "state": state, "since": since, "line": line[:200], "hails": hails, "pull_requests": pull_requests, "report": report,
    }


def read_fleet(db):
    """Every running ship with what it waits on you for: the most pressing state first, then the longest wait."""
    hails, pull_requests = {}, {}
    for row in db.execute("SELECT * FROM entries WHERE resolved_at IS NULL AND kind != 'report' ORDER BY created_at"):
        entry = {**row, "options": json.loads(row["options"]) if row["options"] else None}
        (pull_requests if entry["kind"] == "pr" else hails).setdefault(entry["session_id"], []).append(entry)
    reports = {
        row["session_id"]: {"id": row["id"], "text": row["text"], "created_at": row["created_at"], "unread": row["resolved_at"] is None}
        for row in db.execute("SELECT * FROM entries WHERE id IN (SELECT MAX(id) FROM entries WHERE kind = 'report' GROUP BY session_id)")
    }
    ships = [
        describe_ship(row, hails.get(row["session_id"], []), pull_requests.get(row["session_id"], []), reports.get(row["session_id"]))
        for row in db.execute("SELECT * FROM ships WHERE status != 'left'")
    ]
    ships.sort(key=lambda ship: (SHIP_STATES.index(ship["state"]), ship["since"] or time.time(), ship["name"]))
    return {"ships": ships}
