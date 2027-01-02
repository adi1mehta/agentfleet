"""The fleet log: one SQLite file that every session's hooks write and the bridge reads."""
import hashlib
import json
import os
import re
import sqlite3
import tempfile
import time
import traceback
from collections import Counter

BLOCKING_KINDS = ("question", "refusal", "picker", "permission")
FIX_LIMIT = 3
# A step that links fewer of its mission's pull requests mentions them; one with this many lists them to merge.
MERGE_LIST_SIZE = 3
# This many pull requests of a mission waiting on you need a step that lists them in merge order.
MERGE_STEP_SIZE = 5
# Notices of new comments a pull request's ship gets before you write to it again: fewer when only bots wrote them, which answer each push.
BOT_COMMENT_LIMIT, COMMENT_LIMIT = 3, 10
COMMENT_QUIET_SECONDS, COMMENT_WAIT_SECONDS = 120, 600
# One missed read of the session list marks a running ship as left, so one the bridge didn't stop counts as ended only after this long.
ENDED_AFTER_SECONDS = 600
# The outcome of a report read before the update it waits for; the pull request's next Review line opens it again as the card.
UPDATE_AWAITED = "update awaited"
WAITING_KINDS = {"hailing": BLOCKING_KINDS, "docking": ("pr",), "reporting": ("report",)}
# The patterns that clean up a line slow down with the square of its length.
SUMMARY_SOURCE_LIMIT = 2000
PERIOD_END = r"(?<=\.)(?<!\b[ei]\.[ge]\.)\s+(?![a-z])"
# The place of a step about the machine rather than a repo: a folder name never contains a slash.
MACHINE_PLACE = "/"
# What two questions share when they may be the same decision: a pull request or issue, or this many words that make up this part of the shorter one.
SHARED_WORDS, SHARED_PART = 7, 0.2
QUESTION_WORD = re.compile(r"[a-z0-9]{4,}")
QUESTION_REFERENCE = re.compile(r"(?:/pull/|#|\b(?:PRs?|pull requests?) #?)(\d+)\b|\b([A-Z]{2,}-\d+)\b")
ADDED_COLUMNS = (
    ("entries", "request_key", "TEXT"), ("ships", "status_since", "REAL"), ("ships", "in_turn", "INTEGER"),
    ("entries", "agent_id", "TEXT"), ("ships", "sent_back", "TEXT"), ("ships", "orders_hook", "TEXT"),
    ("ships", "orders_returned_at", "REAL"), ("entries", "repo", "TEXT"), ("entries", "outcome", "TEXT"),
    ("step_waiters", "edit_told_at", "REAL"),
    ("ships", "used_steps", "INTEGER"), ("entries", "told_at", "REAL"), ("missions", "repos", "TEXT"), ("missions", "error", "TEXT"),
    ("ships", "queue_offset", "INTEGER"), ("ships", "bridge_order", "TEXT"), ("briefings", "item_order", "TEXT"), ("briefings", "sections", "TEXT"),
    ("ships", "working_on", "TEXT"), ("ships", "background", "TEXT"), ("ships", "typed_order", "TEXT"), ("ships", "pushed_to", "TEXT"),
    ("entries", "checks_told", "TEXT"), ("entries", "fixes_sent", "INTEGER NOT NULL DEFAULT 0"), ("entries", "conflict_told", "INTEGER NOT NULL DEFAULT 0"),
    ("ships", "fix_notice", "TEXT"), ("entries", "own_words", "TEXT"), ("entries", "own_words_at", "REAL"),
    ("ships", "session_kind", "TEXT"), ("ships", "changes_left", "INTEGER"), ("entries", "asked_about", "TEXT"), ("workers", "merge_told_at", "REAL"), ("entries", "explanation", "TEXT"),
    ("mission_members", "ending_at", "REAL"), ("entries", "unread_call_id", "TEXT"), ("ships", "turn_offset", "INTEGER"),
    ("entries", "review", "TEXT"), ("entries", "reviewed_at", "REAL"), ("ships", "turn_started_at", "REAL"), ("entries", "turn_started_at", "REAL"),
    ("mission_members", "directions_from", "REAL"), ("missions", "lead_prompt", "TEXT"), ("missions", "lead_folder", "TEXT"),
    ("ships", "expected_stop_at", "REAL"), ("ships", "dismissed_at", "REAL"), ("mission_members", "told_at", "REAL"),
    ("missions", "folders", "TEXT"), ("ship_starts", "folder", "TEXT"), ("ship_starts", "prompt", "TEXT"),
    ("ships", "parked", "INTEGER"), ("ships", "start_error", "TEXT"), ("entries", "comments_sent", "INTEGER NOT NULL DEFAULT 0"), ("entries", "bot_comments_sent", "INTEGER NOT NULL DEFAULT 0"),
    ("ships", "question_held", "INTEGER"),
)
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
    turn_started_at REAL,
    sent_back TEXT,
    used_steps INTEGER,
    queue_offset INTEGER,
    turn_offset INTEGER,
    orders_hook TEXT,
    orders_returned_at REAL,
    parked INTEGER,
    start_error TEXT,
    last_order TEXT,
    bridge_order TEXT,
    typed_order TEXT,
    pushed_to TEXT,
    working_on TEXT,
    background TEXT,
    session_kind TEXT,
    changes_left INTEGER,
    expected_stop_at REAL,
    dismissed_at REAL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS entries (
    id INTEGER PRIMARY KEY,
    session_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    text TEXT NOT NULL,
    options TEXT,
    url TEXT,
    request_key TEXT,
    agent_id TEXT,
    repo TEXT,
    created_at REAL NOT NULL,
    resolved_at REAL,
    outcome TEXT,
    told_at REAL
);
CREATE TABLE IF NOT EXISTS step_waiters (
    step_id INTEGER NOT NULL,
    session_id TEXT NOT NULL,
    joined_at REAL NOT NULL,
    told_at REAL,
    PRIMARY KEY (step_id, session_id)
);
CREATE TABLE IF NOT EXISTS step_edits (
    step_id INTEGER NOT NULL,
    session_id TEXT NOT NULL,
    parts TEXT NOT NULL,
    reason TEXT,
    edited_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS briefings (
    session_id TEXT NOT NULL,
    day TEXT NOT NULL,
    text TEXT,
    sections TEXT,
    item_order TEXT,
    covered_until REAL,
    written_at REAL,
    tried_at REAL NOT NULL,
    error TEXT,
    PRIMARY KEY (session_id, day)
);
CREATE TABLE IF NOT EXISTS missions (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    lead TEXT NOT NULL,
    started_at REAL NOT NULL,
    ended_at REAL
);
CREATE UNIQUE INDEX IF NOT EXISTS open_missions ON missions (name COLLATE NOCASE) WHERE ended_at IS NULL;
CREATE TABLE IF NOT EXISTS mission_members (
    session_id TEXT PRIMARY KEY,
    mission_id INTEGER NOT NULL,
    joined_at REAL NOT NULL,
    ending_at REAL
);
CREATE TABLE IF NOT EXISTS merge_step_notices (
    entry_id INTEGER NOT NULL,
    session_id TEXT NOT NULL,
    told_at REAL NOT NULL,
    PRIMARY KEY (entry_id, session_id)
);
CREATE TABLE IF NOT EXISTS mission_notices (
    entry_id INTEGER NOT NULL,
    session_id TEXT NOT NULL,
    told_at REAL,
    PRIMARY KEY (entry_id, session_id)
);
CREATE TABLE IF NOT EXISTS pull_request_comments (
    entry_id INTEGER NOT NULL,
    comment_id TEXT NOT NULL,
    author TEXT,
    from_bot INTEGER NOT NULL,
    url TEXT,
    created_at REAL NOT NULL,
    told_at REAL,
    PRIMARY KEY (entry_id, comment_id)
);
CREATE TABLE IF NOT EXISTS workers (
    session_id TEXT PRIMARY KEY,
    request_id INTEGER NOT NULL UNIQUE,
    merge_told_at REAL
);
CREATE TABLE IF NOT EXISTS tells (
    id INTEGER PRIMARY KEY,
    session_id TEXT NOT NULL,
    sender TEXT NOT NULL,
    text TEXT NOT NULL,
    created_at REAL NOT NULL,
    told_at REAL
);
CREATE TABLE IF NOT EXISTS session_starts (
    short_id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    start_id INTEGER NOT NULL,
    started_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS ship_starts (
    id INTEGER PRIMARY KEY,
    mission_id INTEGER NOT NULL,
    repo TEXT NOT NULL,
    name TEXT NOT NULL,
    words TEXT NOT NULL,
    session_id TEXT,
    error TEXT,
    started_at REAL NOT NULL,
    dismissed_at REAL
);
CREATE TABLE IF NOT EXISTS ship_notices (
    id INTEGER PRIMARY KEY,
    session_id TEXT NOT NULL,
    text TEXT NOT NULL,
    wakes INTEGER NOT NULL,
    mission_id INTEGER,
    created_at REAL NOT NULL,
    told_at REAL
);
CREATE TABLE IF NOT EXISTS github_repos (
    repo TEXT PRIMARY KEY,
    pushed_at TEXT
);
CREATE TABLE IF NOT EXISTS github_reads (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    read_at REAL,
    problem TEXT
);
CREATE TABLE IF NOT EXISTS clones (
    folder TEXT PRIMARY KEY,
    repo TEXT,
    changed_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS start_clones (
    kind TEXT NOT NULL,
    start_id INTEGER NOT NULL,
    repo TEXT NOT NULL,
    folder TEXT NOT NULL,
    PRIMARY KEY (kind, start_id, repo)
);
CREATE TABLE IF NOT EXISTS settings (
    name TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS agent_usage (
    agent TEXT PRIMARY KEY,
    windows TEXT,
    problem TEXT,
    read_at REAL,
    tried_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS pages (
    session_id TEXT NOT NULL,
    url TEXT NOT NULL,
    title TEXT NOT NULL,
    updated_at REAL NOT NULL,
    PRIMARY KEY (session_id, url)
);
"""


def quote_lines(text):
    return "\n".join(f"> {line}" for line in text.splitlines())


def find_fleet_home():
    return os.environ.get("AGENTFLEET_HOME") or os.path.expanduser("~/.agentfleet")


def log_error():
    try:
        with open(os.path.join(find_fleet_home(), "fleet-log-errors.log"), "a") as log:
            log.write(traceback.format_exc())
    except OSError:
        pass


def find_attachments_folder():
    return os.path.join(tempfile.gettempdir(), "agentfleet-attachments")


def open_log():
    home = find_fleet_home()
    os.makedirs(home, exist_ok=True)
    os.chmod(home, 0o700)
    db = sqlite3.connect(os.path.join(home, "fleet.db"), timeout=5)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript(SCHEMA)
    if "mission" in {row["name"] for row in db.execute("PRAGMA table_info(ships)")}:
        try:
            db.execute("ALTER TABLE ships RENAME COLUMN mission TO last_order")
        except sqlite3.OperationalError as error:
            if "no such column" not in str(error):
                raise
    # A log that already holds pull requests tells of no comment older than the column, in one statement so no crash can come in between.
    started = time.time() if db.execute("SELECT 1 FROM entries WHERE kind = 'pr'").fetchone() else 0
    for table, column, column_type in (*ADDED_COLUMNS, ("entries", "comments_from", f"REAL NOT NULL DEFAULT {started}")):
        if column in {row["name"] for row in db.execute(f"PRAGMA table_info({table})")}:
            continue
        try:
            db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {column_type}")
        except sqlite3.OperationalError as error:
            if "duplicate column" not in str(error):
                raise
    db.execute("CREATE UNIQUE INDEX IF NOT EXISTS open_steps ON entries (repo, text COLLATE NOCASE) WHERE kind = 'step' AND resolved_at IS NULL")
    # An open step always has a ship waiting on it, so one filed before ships could join gets its filer.
    waiterless = "FROM entries WHERE kind = 'step' AND resolved_at IS NULL AND id NOT IN (SELECT step_id FROM step_waiters)"
    if db.execute(f"SELECT 1 {waiterless}").fetchone():
        db.execute(f"INSERT OR IGNORE INTO step_waiters (step_id, session_id, joined_at) SELECT id, session_id, created_at {waiterless}")
        db.commit()
    return db


def make_request_key(session_id, tool_name, tool_input):
    request = json.dumps([session_id, tool_name, tool_input], sort_keys=True)
    return hashlib.sha256(request.encode()).hexdigest()[:32]


def find_repo_folder(cwd):
    path = folder = cwd.split("/.claude/worktrees/")[0].rstrip("/")
    while folder:
        if os.path.exists(os.path.join(folder, ".git")):
            return folder
        folder = folder.rpartition("/")[0]
    return path


def name_repo(cwd):
    path = find_repo_folder(cwd)
    name = os.path.basename(path)
    return os.path.basename(os.path.dirname(path)) if name == "main" else name


def check_repo_folder(folder):
    return os.path.exists(os.path.join(folder, ".git"))


def list_used_folders(db):
    """Each repo folder a session ever ran in that is still there, with when one last did, the last used first."""
    used = {}
    for row in db.execute("SELECT cwd, MAX(updated_at) AS used_at FROM ships WHERE cwd IS NOT NULL GROUP BY cwd ORDER BY used_at DESC"):
        used.setdefault(find_repo_folder(row["cwd"]), row["used_at"])
    return {folder: used_at for folder, used_at in used.items() if check_repo_folder(folder)}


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


def add_entry(db, session_id, kind, text, options=None, url=None, request_key=None, agent_id=None, explanation=None, unread_call_id=None):
    db.execute(
        "INSERT INTO entries (session_id, kind, text, options, url, request_key, agent_id, explanation, unread_call_id, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (session_id, kind, text, json.dumps(options) if options is not None else None, url, request_key, agent_id, explanation, unread_call_id, time.time()),
    )


def extend_last_report(db, session_id, text):
    """Add text to the ship's last report, which is then as new as the text; return False when you have read it."""
    return db.execute(
        "UPDATE entries SET text = text || ?, created_at = ? WHERE id = (SELECT MAX(id) FROM entries WHERE session_id = ? AND kind = 'report') AND resolved_at IS NULL",
        (f"\n\n{text.strip()}", time.time(), session_id),
    ).rowcount > 0


def save_page(db, session_id, url, title):
    """Record a page the ship made or changed; a page that holds others' writing comes back without its title."""
    if not title:
        db.execute("UPDATE pages SET updated_at = ? WHERE session_id = ? AND url = ?", (time.time(), session_id, url))
        return
    db.execute(
        "INSERT INTO pages (session_id, url, title, updated_at) VALUES (?, ?, ?, ?)"
        " ON CONFLICT (session_id, url) DO UPDATE SET title = excluded.title, updated_at = excluded.updated_at",
        (session_id, url, title, time.time()),
    )


def find_pull_request_mention(url, text):
    repo, number = url.split("/")[-3], url.split("/")[-1]
    return re.search(rf"{re.escape(url)}(?!\d)|(?<![\w/-]){re.escape(repo)}#{number}\b", text)


def note_pushed_branches(db, session_id, branches):
    """Note the ship's open pull requests on the branches it pushed, for the report that ends its turn."""
    ship = read_ship(db, session_id)
    pushed = json.loads(ship["pushed_to"] or "[]") if ship else []
    for row in db.execute("SELECT url, options FROM entries WHERE session_id = ? AND kind = 'pr' AND resolved_at IS NULL", (session_id,)).fetchall():
        repo = "/".join(row["url"].split("/")[-4:-2]).lower()
        if (repo, json.loads(row["options"] or "{}").get("branch")) in branches and row["url"] not in pushed:
            pushed.append(row["url"])
    if pushed:
        save_ship(db, session_id, pushed_to=json.dumps(pushed))


def describe_turn(db, session_id):
    """What the report that ends a turn answers: your order on the bridge, or the pull requests it pushed to and the prompt you typed."""
    ship = read_ship(db, session_id)
    if not ship:
        return None
    pushed, fix = json.loads(ship["pushed_to"] or "[]"), json.loads(ship["fix_notice"] or "{}")
    rows = db.execute("SELECT url FROM entries WHERE session_id = ? AND kind = 'pr' AND resolved_at IS NULL ORDER BY id", (session_id,))
    # A turn a fix notice reached answers it, pushed or not: when the failure isn't the code's, its report says so.
    urls = [row["url"] for row in rows if row["url"] in pushed or row["url"] in fix.get("pull_requests", [])]
    updated = {"pull_requests": urls} if urls else {}
    if ship["bridge_order"]:
        return {"order": ship["bridge_order"], **updated}
    if fix and updated:
        return {**updated, "fix": {key: fix[key] for key in ("failed", "base", "commenters") if key in fix}}
    return {**updated, **({"after": ship["typed_order"]} if ship["typed_order"] else {})} if updated else None


def add_report(db, session_id, text, options):
    """Add a turn's report, with when its turn began; an update to a pull request takes the card of the ship's older update to it."""
    # A ship marked as left still counts: one list of sessions can miss it.
    ship = db.execute("SELECT turn_started_at FROM ships WHERE session_id = ?", (session_id,)).fetchone()
    started = ship["turn_started_at"] if ship else None
    if not (options or {}).get("pull_requests"):
        options, started = inherit_updates(db, session_id, text, options, started)
    for url in (options or {}).get("pull_requests", []):
        drop_update(db, session_id, url)
    add_entry(db, session_id, "report", text, options=options)
    db.execute("UPDATE entries SET turn_started_at = ? WHERE id = last_insert_rowid()", (started,))


def list_awaited_reports(db, session_id):
    """The ship's open reports and those read before their update, with what each answers."""
    return db.execute(
        "SELECT id, options, turn_started_at FROM entries WHERE session_id = ? AND kind = 'report' AND (resolved_at IS NULL OR outcome = ?) AND options IS NOT NULL ORDER BY id",
        (session_id, UPDATE_AWAITED),
    ).fetchall()


def inherit_updates(db, session_id, text, options, started):
    """What a report of a turn that pushed nothing takes from older updates to the pull requests it names, such as "ready to merge" once the tests ran."""
    inherited, urls = {}, []
    for row in list_awaited_reports(db, session_id):
        older = json.loads(row["options"])
        named = [url for url in older.get("pull_requests", []) if find_own_mention(url, text)]
        if named:
            urls += named
            inherited = {key: older[key] for key in ("after", "fix") if key in older}
            # A Review line that changed since the push still counts.
            started = min(started or 0, row["turn_started_at"] or 0)
    return ({**inherited, **(options or {}), "pull_requests": urls} if urls else options), started


def drop_update(db, session_id, url):
    """Take the pull request off the ship's open reports and those read before their update; one left updating none stays a plain report."""
    for row in list_awaited_reports(db, session_id):
        options = json.loads(row["options"])
        if url not in options.get("pull_requests", []):
            continue
        options["pull_requests"].remove(url)
        if not options["pull_requests"]:
            del options["pull_requests"]
            options.pop("after", None)
        db.execute("UPDATE entries SET options = ? WHERE id = ?", (json.dumps(options) if options else None, row["id"]))


def find_bare_mention(url, text):
    return re.search(rf"(?<![\w#/-])#{url.split('/')[-1]}\b", text)


def find_own_mention(url, text):
    number = url.split("/")[-1]
    return find_pull_request_mention(url, text) or re.search(rf"(?<![\w#/-])#{number}\b|\b(?:PR|pull request) {number}\b", text)


def quote_mention(url, text, find=find_pull_request_mention):
    """The paragraphs of the text that name the pull request, and of a list only the items that do."""
    parts = re.split(r"\n\s*\n|\n(?=(?:[-*+]|\d+[.)])\s)", text)
    return "\n\n".join(part.strip() for part in parts if find(url, part))


def note_pull_request_words(db, session_id, text):
    rows = db.execute("SELECT id, url, own_words FROM entries WHERE session_id = ? AND kind = 'pr' AND resolved_at IS NULL", (session_id,)).fetchall()
    for row in rows:
        if find_own_mention(row["url"], text) and (words := quote_mention(row["url"], text, find_own_mention)) != row["own_words"]:
            db.execute("UPDATE entries SET own_words = ?, own_words_at = ? WHERE id = ?", (words, time.time(), row["id"]))


def list_words(db, pull_request):
    """The newest message its own ship wrote that names it, then what each other ship last said about it, newest first: only the parts
    that name it."""
    url, words = pull_request["url"], {}
    for row in db.execute(
        "SELECT session_id, text, entries.created_at, COALESCE(name, substr(session_id, 1, 8)) AS ship FROM entries JOIN ships USING (session_id)"
        " WHERE kind IN ('report', 'question') AND entries.created_at > ? AND session_id != ? ORDER BY entries.id DESC",
        (pull_request["created_at"], pull_request["session_id"]),
    ):
        if row["session_id"] not in words and find_pull_request_mention(url, row["text"]):
            words[row["session_id"]] = {**row, "text": quote_mention(url, row["text"])}
    if not pull_request["own_words"]:
        return list(words.values())
    [name] = db.execute("SELECT COALESCE(name, substr(session_id, 1, 8)) FROM ships WHERE session_id = ?", (pull_request["session_id"],)).fetchone()
    own = {"session_id": pull_request["session_id"], "text": pull_request["own_words"], "created_at": pull_request["own_words_at"], "ship": name}
    return [own, *words.values()]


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


def clear_prompts(db, session_id, running_agents=None):
    """Clear a ship's pickers and permission prompts; a background agent's stay while it runs, or when nobody says which do."""
    rows = db.execute(
        "SELECT id, agent_id FROM entries WHERE session_id = ? AND kind IN ('picker', 'permission') AND resolved_at IS NULL", (session_id,)
    ).fetchall()
    clear_messages(db, [
        row["id"] for row in rows
        if row["agent_id"] is None or (running_agents is not None and row["agent_id"] not in running_agents)
    ])


def clear_agent_prompts(db, session_id, agent_id):
    rows = db.execute(
        "SELECT id FROM entries WHERE session_id = ? AND agent_id = ? AND kind = 'permission' AND resolved_at IS NULL", (session_id, agent_id)
    ).fetchall()
    clear_messages(db, [row["id"] for row in rows])


def start_ship_turn(db, session_id):
    reply = read_sent_back(db, session_id)
    if reply:
        add_entry(db, session_id, "report", reply)
    save_ship(db, session_id, status="working", in_turn=True, turn_started_at=time.time(), sent_back=None, used_steps=None)
    clear_api_errors(db, session_id)


def clear_api_errors(db, session_id):
    db.execute(
        "UPDATE entries SET resolved_at = ? WHERE session_id = ? AND kind = 'report' AND resolved_at IS NULL AND json_extract(options, '$.error') IS NOT NULL",
        (time.time(), session_id),
    )


def save_last_order(db, session_id, order):
    """The order becomes the ship's last, and the one its next report answers, and clears the question and reports that were open when you sent it."""
    first_line = read_first_line(order["text"])[:200]
    save_ship(db, session_id, last_order=first_line, bridge_order=first_line)
    db.execute(
        "UPDATE entries SET resolved_at = ? WHERE session_id = ? AND kind IN ('question', 'refusal', 'report') AND created_at < ? AND resolved_at IS NULL",
        (time.time(), session_id, order["sent_at"]),
    )
    forget_awaited_updates(db, session_id, before=order["sent_at"])
    reset_comment_count(db, session_id)


def forget_awaited_updates(db, session_id, ids=None, before=None):
    # A report you read before its line changed comes back as its card unless you have since prompted the ship, or a merge named it.
    db.execute(
        "UPDATE entries SET outcome = NULL WHERE session_id = ? AND kind = 'report' AND outcome = ?"
        " AND (? IS NULL OR id IN (SELECT value FROM json_each(?))) AND (? IS NULL OR created_at < ?)",
        (session_id, UPDATE_AWAITED, None if ids is None else 1, json.dumps(ids or []), before, before),
    )


def return_orders(db, session_id):
    """Keep every order sent until now from running, so none starts in a session you resume or uses itself up on an API error."""
    save_ship(db, session_id, orders_returned_at=time.time())
    return_tells(db, session_id)


def return_tells(db, session_id, reason="an API error ended its turn, or it stopped or restarted, before it could take it"):
    """Give each lead back what it told a session that never took it; it is then as good as told, so the session doesn't wait for it."""
    ship = db.execute("SELECT COALESCE(name, substr(session_id, 1, 8)) AS name, COALESCE(repo, 'unknown') AS repo FROM ships WHERE session_id = ?", (session_id,)).fetchone()
    for tell in db.execute("SELECT * FROM tells WHERE session_id = ? AND told_at IS NULL ORDER BY id", (session_id,)).fetchall():
        db.execute("UPDATE tells SET told_at = ? WHERE id = ?", (time.time(), tell["id"]))
        add_ship_notice(db, tell["sender"], f"{ship['name']} ({ship['repo']}) never got your message: {reason}."
                        f" If it still applies, send it again with agentfleet tell.\n{quote_lines(tell['text'])}")


def describe_order(db, order):
    ship = db.execute("SELECT name, orders_returned_at FROM ships WHERE session_id = ?", (order["session_id"],)).fetchone()
    return {
        "id": order["id"], "session_id": order["session_id"], "step_id": None, "text": order["text"], "ship": ship["name"] or order["session_id"][:8],
        "returned": order["sent_at"] < (ship["orders_returned_at"] or 0),
    }


def count_open_entries(db, session_id, kinds):
    marks = ", ".join("?" for _ in kinds)
    return db.execute(
        f"SELECT COUNT(*) FROM entries WHERE session_id = ? AND kind IN ({marks}) AND resolved_at IS NULL",
        (session_id, *kinds),
    ).fetchone()[0]


def check_entry_open(db, entry_id):
    row = db.execute("SELECT resolved_at FROM entries WHERE id = ?", (entry_id,)).fetchone()
    return row is not None and row["resolved_at"] is None


def check_similar_questions(first, second):
    references = [{number or issue for number, issue in QUESTION_REFERENCE.findall(text)} for text in (first, second)]
    words = [set(QUESTION_WORD.findall(text.lower())) for text in (first, second)]
    shared = len(words[0] & words[1])
    return bool(references[0] & references[1]) or shared >= SHARED_WORDS and shared >= SHARED_PART * min(map(len, words))


def hold_similar_question(db, session_id, text):
    """The pickers like this question that other sessions have open, when it should go back to its ship; the next question it asks goes through."""
    ship = read_ship(db, session_id)
    rows = [] if ship and ship["question_held"] else db.execute(
        "SELECT session_id, text, options, COALESCE(name, substr(session_id, 1, 8)) AS ship FROM entries JOIN ships USING (session_id)"
        " WHERE kind = 'picker' AND resolved_at IS NULL AND status != 'left' AND session_id != ? ORDER BY entries.id", (session_id,),
    ).fetchall()
    similar = [row for row in rows if check_similar_questions(row["text"], text)]
    save_ship(db, session_id, question_held=bool(similar))
    return similar


def quote_open_question(db, picker):
    mission = find_ship_mission(db, picker["session_id"])
    lines = [f"{question['question']}\nOptions: {' / '.join(question['options'])}" for question in json.loads(picker["options"])]
    return f"From {picker['ship']}{', on the mission ' + mission['name'] if mission else ''}:\n" + quote_lines("\n".join(lines))


def resolve_request(db, request_key):
    db.execute("UPDATE entries SET resolved_at = ? WHERE request_key = ? AND resolved_at IS NULL", (time.time(), request_key))


def clear_messages(db, ids, plain=()):
    now = time.time()
    db.executemany(
        "UPDATE entries SET resolved_at = ?, outcome = CASE kind WHEN 'step' THEN 'dismissed' END WHERE id = ? AND resolved_at IS NULL",
        [(now, entry_id) for entry_id in ids],
    )
    # The page read these as plain reports, so one that pushed can still open as its update card; one may be an update already.
    db.executemany(
        "UPDATE entries SET outcome = ? WHERE id = ? AND kind = 'report' AND resolved_at = ? AND json_array_length(options, '$.pull_requests') > 0"
        " AND json_type(options, '$.order') IS NULL AND json_type(options, '$.fix') IS NULL",
        [(UPDATE_AWAITED, entry_id, now) for entry_id in plain],
    )
    if plain:
        reopen_updates(db)


def reopen_updates(db):
    db.execute(
        "UPDATE entries SET resolved_at = NULL, outcome = NULL WHERE kind = 'report' AND outcome = ? AND EXISTS (SELECT 1 FROM entries AS pr,"
        " json_each(entries.options, '$.pull_requests') AS pushed WHERE pr.kind = 'pr' AND pr.resolved_at IS NULL AND pr.url = pushed.value"
        " AND pr.reviewed_at > COALESCE(entries.turn_started_at, 0))",
        (UPDATE_AWAITED,),
    )


def restore_messages(db, ids):
    db.executemany(
        "UPDATE OR IGNORE entries SET resolved_at = NULL, outcome = NULL WHERE id = ?"
        " AND CASE kind WHEN 'step' THEN outcome IN ('done', 'dismissed') WHEN 'worker' THEN 0 ELSE session_id IN (SELECT session_id FROM ships WHERE status != 'left') END",
        [(entry_id,) for entry_id in ids],
    )
    db.executemany(
        "UPDATE step_waiters SET told_at = NULL WHERE step_id = ? AND EXISTS (SELECT 1 FROM entries WHERE id = step_id AND resolved_at IS NULL)",
        [(entry_id,) for entry_id in ids],
    )
    # A step filed again since stays settled, and the ships whose check is taken back wait on the newer one.
    for step in db.execute(
        "SELECT newer.id, newer.repo, newer.text, step_waiters.session_id FROM step_waiters JOIN entries AS old ON old.id = step_id"
        " JOIN entries AS newer ON newer.kind = 'step' AND newer.resolved_at IS NULL AND newer.repo = old.repo AND newer.text = old.text COLLATE NOCASE"
        f" WHERE old.resolved_at IS NOT NULL AND step_waiters.told_at IS NULL AND step_id IN ({', '.join('?' * len(ids))})", list(ids),
    ).fetchall():
        add_waiter(db, step, step["session_id"])


def check_review_filled(review):
    return bool(review) and not review.lower().startswith("pending")


def save_review(db, entry_id, review):
    # The time stays while the value does, so a refresh doesn't pass an old review off as one run after a later turn began.
    db.execute(
        "UPDATE entries SET reviewed_at = CASE WHEN NOT ? THEN NULL WHEN review IS ? AND reviewed_at IS NOT NULL THEN reviewed_at ELSE ? END,"
        " review = ? WHERE id = ?",
        (check_review_filled(review), review, time.time(), review, entry_id),
    )
    reopen_updates(db)


def save_pull_request(db, entry_id, title, details):
    db.execute("UPDATE entries SET text = ?, options = ? WHERE id = ?", (title, json.dumps(details), entry_id))
    # A commit whose checks all passed starts the count of fixes again; GitHub lists no checks at all right after a push.
    if details["passed"] and not details["failed"] and not details["running"]:
        db.execute("UPDATE entries SET fixes_sent = 0 WHERE id = ?", (entry_id,))
    # Only a branch GitHub found mergeable is told of its next conflict; it answers UNKNOWN while it works that out.
    if details["mergeable"]:
        db.execute("UPDATE entries SET conflict_told = 0 WHERE id = ?", (entry_id,))


def list_unread_subjects(db, since):
    """The open pull requests that a picker opened after `since` names and the bridge hasn't read since it opened."""
    pickers = db.execute("SELECT text, asked_about FROM entries WHERE kind = 'picker' AND resolved_at IS NULL AND created_at > ?", (since,)).fetchall()
    pull_requests = db.execute("SELECT id, url FROM entries WHERE kind = 'pr' AND resolved_at IS NULL").fetchall() if pickers else []
    return {row["id"] for picker in pickers for row in pull_requests if row["url"] not in json.loads(picker["asked_about"] or "{}") and find_own_mention(row["url"], picker["text"])}


def describe_progress(details):
    failed = details["failed"]
    checks = f"{failed[0]} failed" if len(failed) == 1 else f"{len(failed)} checks failed" if failed else "all checks passed" if details["passed"] and not details["running"] else None
    return {"head": details["head"], "draft": details["draft"], "checks": checks}


def describe_change(before, now):
    moved = before["head"] != now["head"]
    parts = ["new commits"] if moved else []
    if now["checks"] and (moved or now["checks"] != before["checks"]):
        parts.append(now["checks"])
    if before["draft"] and not now["draft"]:
        parts.append("marked ready for review")
    return join_names(parts) if parts else None


def note_question_changes(db, url, read_at, details=None, state=None):
    """Save on each open picker that names the pull request how it stood when the bridge first read it after the picker opened, then what
    changed since. What the log held when the picker opened can be a minute old, and the ship's own push would count as a change."""
    for picker in db.execute("SELECT id, text, asked_about, created_at FROM entries WHERE kind = 'picker' AND resolved_at IS NULL").fetchall():
        asked_about = json.loads(picker["asked_about"] or "{}")
        subject = asked_about.get(url)
        if subject:
            change = {"merged": "merged", "closed": "closed without merging"}.get(state) or describe_change(subject["before"], describe_progress(details))
            if change == subject["change"]:
                continue
            subject.update(change=change, at=time.time())
        elif details and picker["created_at"] < read_at and find_own_mention(url, picker["text"]):
            asked_about[url] = {"before": describe_progress(details), "change": None}
        else:
            continue
        db.execute("UPDATE entries SET asked_about = ? WHERE id = ?", (json.dumps(asked_about), picker["id"]))


def list_question_changes(asked_about):
    return [
        {"pull_request": "#".join(url.split("/")[-3::2]), "text": f"{subject['change'][0].upper()}{subject['change'][1:]} since this was asked", "at": subject["at"]}
        for url, subject in json.loads(asked_about or "{}").items() if subject["change"]
    ]


def list_seen_comments(db, entry_id):
    return {row["comment_id"] for row in db.execute("SELECT comment_id FROM pull_request_comments WHERE entry_id = ?", (entry_id,))}


def save_comments(db, entry_id, comments):
    """Keep each comment's author and link, never its text; one the ship isn't told of counts as told."""
    db.executemany(
        "INSERT OR IGNORE INTO pull_request_comments (entry_id, comment_id, author, from_bot, url, created_at, told_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        [(entry_id, comment["id"], comment["author"], comment["from_bot"], comment["url"], comment["created_at"], None if comment["counts"] else time.time())
         for comment in comments],
    )


def reset_comment_count(db, session_id):
    db.execute("UPDATE entries SET comments_sent = 0, bot_comments_sent = 0 WHERE session_id = ? AND kind = 'pr' AND resolved_at IS NULL", (session_id,))


def list_untold_comments(db, entry_id):
    rows = db.execute("SELECT * FROM pull_request_comments WHERE entry_id = ? AND told_at IS NULL ORDER BY created_at, comment_id", (entry_id,))
    return [dict(row) for row in rows]


def check_bots_only(comments):
    return all(comment["from_bot"] for comment in comments)


def check_comments_held(pull_request, comments):
    used = pull_request["comments_sent"] >= COMMENT_LIMIT or check_bots_only(comments) and pull_request["bot_comments_sent"] >= BOT_COMMENT_LIMIT
    return bool(comments) and used


def check_fixes_used(pull_request):
    """Whether the bridge stopped sending the ship back, so its failing checks wait on you."""
    details = json.loads(pull_request["options"] or "{}")
    return bool(details.get("failed")) and pull_request["fixes_sent"] >= FIX_LIMIT and details.get("head") != pull_request["checks_told"]


def check_comments_settled(comments):
    """Whether nobody added a comment for a while, or the first has waited long enough, so comments close together make one notice."""
    times, now = [comment["created_at"] for comment in comments], time.time()
    return bool(times) and (now - max(times) >= COMMENT_QUIET_SECONDS or now - min(times) >= COMMENT_WAIT_SECONDS)


# The ships a notice can reach now. None goes while an API error that ended the ship's last turn is open, since it would wake the ship
# into the same error; the next turn's start clears it.
TAKES_NOTICES = (
    "ships.status != 'left' AND ships.orders_hook IS NOT NULL AND NOT EXISTS (SELECT 1 FROM entries AS errors WHERE errors.session_id = ships.session_id"
    " AND errors.kind = 'report' AND errors.resolved_at IS NULL AND json_extract(errors.options, '$.error') IS NOT NULL)"
)


def list_fix_notices(db, session_id=None):
    """The failing checks, conflicts and comments each ship that takes orders hasn't been told of, by ship: checks once a commit's have all
    finished, once per commit and at most FIX_LIMIT times without a commit whose checks pass; comments once they settle, or with a fix that
    is due."""
    rows = db.execute(
        "SELECT entries.*, COALESCE(ships.name, substr(entries.session_id, 1, 8)) AS ship FROM entries JOIN ships USING (session_id)"
        f" WHERE kind = 'pr' AND resolved_at IS NULL AND {TAKES_NOTICES} AND (? IS NULL OR entries.session_id = ?) ORDER BY entries.id",
        (session_id, session_id),
    ).fetchall()
    notices = {}
    for row in rows:
        details = json.loads(row["options"] or "{}")
        head = details.get("head")
        failed = details.get("failed") if head and head != row["checks_told"] and not details.get("running") and row["fixes_sent"] < FIX_LIMIT else []
        conflict = bool(details.get("conflicts") and not row["conflict_told"])
        comments = list_untold_comments(db, row["id"])
        if check_comments_held(row, comments) or not (failed or conflict or check_comments_settled(comments)):
            comments = []
        if failed or conflict or comments:
            fix = {
                "id": row["id"], "url": row["url"], "ship": row["ship"], "head": head, "failed": failed or [], "conflict": conflict,
                "base": details.get("base"), "comments": comments,
            }
            notices.setdefault(row["session_id"], []).append(fix)
    return notices


def take_fix_notice(db, session_id):
    """Mark what the ship is told, and keep it on the ship, with what the turn was told before, so the report that ends it says what it answers."""
    fixes = list_fix_notices(db, session_id).get(session_id, [])
    if fixes:
        mark_fixes_told(db, fixes, counted=True)
        earlier = json.loads(read_ship(db, session_id)["fix_notice"] or "{}")
        join_new = lambda key, found: list(dict.fromkeys([*earlier.get(key, []), *found]))
        commenters = join_new("commenters", list_commenters([comment for fix in fixes for comment in fix["comments"]]))
        save_ship(db, session_id, fix_notice=json.dumps({
            "pull_requests": join_new("pull_requests", [fix["url"] for fix in fixes]), "failed": join_new("failed", [name for fix in fixes for name in fix["failed"]]),
            "base": next((fix["base"] for fix in fixes if fix["conflict"]), earlier.get("base")),
            **({"commenters": commenters} if commenters else {}),
        }))
    return fixes


def list_merge_step_notices(db, session_id=None):
    """What each lead that takes orders hears when MERGE_STEP_SIZE pull requests of its mission wait on you and an open step doesn't list
    them all: once per pull request, and not for one a settled step listed, since you or the lead closed that step."""
    leads = {
        row["session_id"]: row for row in db.execute(
            f"SELECT session_id, COALESCE(name, substr(session_id, 1, 8)) AS ship FROM ships WHERE {TAKES_NOTICES} AND (? IS NULL OR session_id = ?)",
            (session_id, session_id),
        )
    }
    rows = db.execute(
        f"SELECT entries.id, url, reviewed_at, status, in_turn, {PULL_REQUEST_TURN_ENDED}, CASE WHEN missions.id IS NULL THEN entries.session_id ELSE lead END AS lead"
        " FROM entries JOIN ships USING (session_id) LEFT JOIN mission_members USING (session_id) LEFT JOIN missions ON missions.id = mission_id"
        " WHERE kind = 'pr' AND resolved_at IS NULL AND ended_at IS NULL ORDER BY entries.id"
    ).fetchall()
    waiting = {}
    for row in rows:
        if row["lead"] in leads and check_ready(row, row if row["status"] != "left" else None):
            waiting.setdefault(row["lead"], []).append(row)
    waiting = {lead: found for lead, found in waiting.items() if len(found) >= MERGE_STEP_SIZE}
    if not waiting:
        return {}
    steps = list_steps_to_show(db)
    settled = [
        {"text": row["text"], "options": json.loads(row["options"]), "waiters": [{"session_id": row["session_id"]}]}
        for row in db.execute("SELECT session_id, text, options FROM entries WHERE kind = 'step' AND resolved_at IS NOT NULL")
    ]
    add_listed_pull_requests(db, settled)
    places = {listed["id"]: step["id"] for step in steps for listed in step["pull_requests"]}
    heard = {(row["entry_id"], row["session_id"]) for row in db.execute("SELECT entry_id, session_id FROM merge_step_notices")}
    closed = {listed["id"] for step in settled for listed in step["pull_requests"]}
    notices = {}
    for lead, found in waiting.items():
        missing = [row for row in found if row["id"] not in places]
        if any(row["id"] not in closed and (row["id"], lead) not in heard for row in missing):
            notices[lead] = {
                "ship": leads[lead]["ship"], "count": len(found), "step_id": next((places[row["id"]] for row in found if row["id"] in places), None),
                "missing": [{"id": row["id"], "url": row["url"]} for row in missing],
            }
    return notices


def take_merge_step_notice(db, session_id):
    notice = list_merge_step_notices(db, session_id).get(session_id)
    if notice:
        mark_merge_step_told(db, session_id, [row["id"] for row in notice["missing"]])
    return notice


def mark_merge_step_told(db, session_id, ids):
    db.executemany("INSERT OR REPLACE INTO merge_step_notices (entry_id, session_id, told_at) VALUES (?, ?, ?)", [(entry_id, session_id, time.time()) for entry_id in ids])


def join_names(names):
    return ", ".join(names[:-1]) + ("," if len(names) > 2 else "") + " and " + names[-1] if len(names) > 1 else names[0]


def list_commenters(comments):
    return list(dict.fromkeys(comment["author"] for comment in comments))


def mark_fixes_told(db, fixes, counted):
    for fix in fixes:
        if fix["failed"]:
            db.execute("UPDATE entries SET checks_told = ?, fixes_sent = fixes_sent + ? WHERE id = ?", (fix["head"], int(counted), fix["id"]))
        if fix["conflict"]:
            db.execute("UPDATE entries SET conflict_told = 1 WHERE id = ?", (fix["id"],))
        if fix["comments"]:
            db.execute(
                "UPDATE entries SET comments_sent = comments_sent + ?, bot_comments_sent = bot_comments_sent + ? WHERE id = ?",
                (int(counted), int(counted and check_bots_only(fix["comments"])), fix["id"]),
            )
            db.executemany(
                "UPDATE pull_request_comments SET told_at = ? WHERE entry_id = ? AND comment_id = ?",
                [(time.time(), fix["id"], comment["comment_id"]) for comment in fix["comments"]],
            )


def close_pull_request(db, pull_request, state):
    """Clear a pull request that merged or closed, with the reports that name it. Its ship is told, and so is its mission's lead,
    unless no hook of theirs waits for orders."""
    session_id = pull_request["session_id"]
    reports = db.execute(
        "SELECT id, text, options FROM entries WHERE session_id = ? AND kind = 'report' AND (resolved_at IS NULL OR outcome = ?)", (session_id, UPDATE_AWAITED),
    ).fetchall()
    named = [report["id"] for report in reports if find_pull_request_mention(pull_request["url"], report["text"]) or find_bare_mention(pull_request["url"], report["text"])]
    listed = [report["id"] for report in reports if pull_request["url"] in json.loads(report["options"] or "{}").get("pull_requests", [])]
    clear_messages(db, named + listed)
    # One that only lists it may still wait on another pull request's line; drop_update takes this one off it.
    forget_awaited_updates(db, session_id, named)
    drop_update(db, session_id, pull_request["url"])
    ship, now = read_ship(db, session_id), time.time()
    # You may have dismissed it while GitHub was asked, and then its ship isn't told.
    closed = db.execute(
        "UPDATE entries SET resolved_at = ?, outcome = ?, told_at = ? WHERE id = ? AND resolved_at IS NULL",
        (now, state, None if ship and ship["orders_hook"] else now, pull_request["id"]),
    ).rowcount
    if closed:
        db.execute(
            "INSERT OR IGNORE INTO mission_notices (entry_id, session_id) SELECT ?, lead FROM mission_members JOIN missions ON missions.id = mission_id"
            " JOIN ships ON ships.session_id = lead WHERE mission_members.session_id = ? AND ended_at IS NULL AND lead != ? AND orders_hook IS NOT NULL AND status != 'left'",
            (pull_request["id"], session_id, session_id),
        )


def list_untold_pull_requests(db, session_id=None):
    """Each ship's pull requests that merged or closed, and its mission's that its lead hears of, with the session that opened them."""
    return db.execute(
        "SELECT entries.id, entries.session_id, url, outcome, ships.name AS ship, NULL AS member, 0 AS worker, 0 AS ended,"
        " entries.resolved_at < COALESCE(ships.orders_returned_at, 0) AS returned"
        " FROM entries JOIN ships USING (session_id) WHERE kind = 'pr' AND told_at IS NULL AND outcome IS NOT NULL AND (? IS NULL OR entries.session_id = ?)"
        # Once the bridge stopped a ship, its lead's own notice hands the lead these steps.
        " AND NOT (status = 'left' AND EXISTS (SELECT 1 FROM mission_notices WHERE entry_id = entries.id"
        " AND COALESCE(mission_notices.told_at, expected_stop_at) >= expected_stop_at))"
        " UNION ALL SELECT entries.id, notices.session_id, url, outcome, ships.name, COALESCE(members.name, substr(entries.session_id, 1, 8)),"
        " entries.session_id IN (SELECT session_id FROM workers) AND COALESCE(members.status, 'left') != 'left',"
        " COALESCE(members.status, 'left') = 'left' AND (members.expected_stop_at IS NOT NULL OR COALESCE(members.status_since, 0) < ?),"
        " entries.resolved_at < COALESCE(ships.orders_returned_at, 0) FROM mission_notices AS notices JOIN entries ON entries.id = entry_id"
        " JOIN ships ON ships.session_id = notices.session_id LEFT JOIN ships AS members ON members.session_id = entries.session_id"
        " WHERE notices.told_at IS NULL AND (? IS NULL OR notices.session_id = ?) ORDER BY id",
        (session_id, session_id, time.time() - ENDED_AFTER_SECONDS, session_id, session_id),
    ).fetchall()


def list_notices(db):
    """One notice per ship for what waits, and one for what an exit or API error held back, shaped like an order."""
    notices = {}
    for row in list_untold_pull_requests(db):
        notices.setdefault((row["session_id"], row["returned"]), []).append(row)
    return [
        {
            "id": "notice-" + "-".join(str(row["id"]) for row in rows), "session_id": session_id, "step_id": None, "notice": True,
            "ship": rows[0]["ship"] or session_id[:8], "returned": bool(returned), "text": "\n".join(describe_notice_line(row) for row in rows),
        }
        for (session_id, returned), rows in notices.items()
    ]


def describe_notice_line(row):
    if row["member"]:
        return f"{row['member']}'s pull request {'merged' if row['outcome'] == 'merged' else 'closed without merging'}: {row['url']}"
    return f"{'Merged' if row['outcome'] == 'merged' else 'Closed without merging'}: {row['url']}"


def take_notice(db, session_id):
    rows = [row for row in list_untold_pull_requests(db, session_id) if not row["returned"]]
    if rows:
        mark_notices_told(db, session_id, [row["id"] for row in rows])
    if any(not row["member"] and row["outcome"] == "merged" for row in rows):
        # Taking a notice starts the turn that does the merge steps, and the bridge stops the worker once that turn ends.
        db.execute("UPDATE workers SET merge_told_at = ? WHERE session_id = ?", (time.time(), session_id))
    return rows


def mark_notices_told(db, session_id, ids):
    marks = ", ".join("?" for _ in ids)
    told = db.execute(
        f"UPDATE entries SET told_at = ? WHERE session_id = ? AND kind = 'pr' AND told_at IS NULL AND outcome IS NOT NULL AND id IN ({marks})",
        (time.time(), session_id, *ids),
    ).rowcount
    told += db.execute(
        f"UPDATE mission_notices SET told_at = ? WHERE session_id = ? AND told_at IS NULL AND entry_id IN ({marks})", (time.time(), session_id, *ids),
    ).rowcount
    return told > 0


def mark_ship_left(db, session_id):
    save_ship(db, session_id, status="left", parked=False)
    return_orders(db, session_id)
    # One missed read of the session list also lands here, so the marks to stop it stay until it starts again.
    resolve_entries(db, session_id, BLOCKING_KINDS)


def check_ship_kept(db, session_id):
    """Whether a background ship whose process is gone stays on its mission, where an order starts it again: the mission is open, or the bridge
    has yet to end the ship with it, and the bridge didn't stop the ship."""
    return db.execute(
        "SELECT 1 FROM ships JOIN mission_members USING (session_id) JOIN missions ON missions.id = mission_id"
        " WHERE session_id = ? AND session_kind = 'background' AND expected_stop_at IS NULL AND (ended_at IS NULL OR ending_at IS NOT NULL AND status != 'left')", (session_id,),
    ).fetchone() is not None


def park_ship(db, session_id):
    save_ship(db, session_id, status="idle", parked=True, in_turn=False, background=None)
    # Its messages wait for it like any ship's, though a session that exits clears its hook: the next start sets its own.
    db.execute("UPDATE ships SET orders_hook = 'parked' WHERE session_id = ? AND orders_hook IS NULL", (session_id,))
    # Nothing is left to take the answer to an open picker or permission prompt.
    resolve_entries(db, session_id, ("picker", "permission"))


def clear_stop_marks(db, session_id):
    db.execute("UPDATE workers SET merge_told_at = NULL WHERE session_id = ?", (session_id,))
    db.execute("UPDATE mission_members SET ending_at = NULL WHERE session_id = ?", (session_id,))


def choose_state(ship, kinds):
    if kinds & set(BLOCKING_KINDS):
        return "hailing"
    if check_in_turn(ship):
        return "underway"
    if "pr" in kinds:
        return "docking"
    if "report" in kinds:
        return "reporting"
    return "underway" if ship["status"] == "working" else "standing_by"


def check_in_turn(ship):
    # Claude Code also calls a session busy while a background task outlasts its turn.
    return ship["status"] == "working" and ship["in_turn"] != 0


def read_first_line(text):
    return next((line.strip() for line in (text or "").splitlines() if line.strip()), "")


def strip_markdown(line):
    line = re.sub(r"\[([^\]]+)\]\([^)\s]+\)", r"\1", line)
    return re.sub(r"^(?:#{1,6}|[>*-]|\d+[.)])\s+|\*\*|`", "", line)


def split_first_sentence(text):
    lines = [strip_markdown(line.strip()) for line in text[:SUMMARY_SOURCE_LIMIT].splitlines() if not re.fullmatch(r"\s*(?:```.*|[|:\s-]*)", line)]
    first, rest = (lines[0], lines[1:]) if lines else ("", [])
    end = re.search(rf"(?<=[!?:])\s+|{PERIOD_END}", first)
    if end:
        first, rest = first[:end.start()], [first[end.end():], *rest]
    return first, " ".join(rest)


def find_question_sentence(text):
    sentences = re.split(rf"(?<=[!?])\s+|{PERIOD_END}", " ".join(strip_markdown(line.strip()) for line in text[:SUMMARY_SOURCE_LIMIT].splitlines()).strip())
    return next((sentence for sentence in sentences if sentence.endswith("?")), split_first_sentence(text)[0])


def write_message_title(entry):
    if entry["kind"] == "pr":
        number = entry["url"].rsplit("/", 1)[1]
        return f"PR {number}: {entry['text']}" if entry["text"] else f"PR {number}"
    if entry["kind"] in ("permission", "step"):
        return entry["text"]
    if entry["kind"] == "worker":
        return f"A worker at {entry['repo']}: {read_first_line(entry['text'])}"
    if entry["kind"] == "refusal":
        return f"Auto mode refused {entry['options']['call']}"
    if entry["kind"] == "question" or not entry["options"]:
        return find_question_sentence(entry["text"])
    first, *others = entry["options"]
    label = f"{first['header']}: " if first.get("header") else ""
    return label + find_question_sentence(first["question"]) + (f" (and {len(others)} more)" if others else "")


def describe_message(row):
    entry = {**row, "options": json.loads(row["options"]) if row["options"] else None}
    title, preview = split_first_sentence(row["text"]) if row["kind"] == "report" else (write_message_title(entry), "")
    return {**entry, "title": title[:200], "preview": preview[:240], "changes": list_question_changes(row["asked_about"])}


def list_steps_to_show(db):
    steps = list_open_steps(db)
    add_listed_pull_requests(db, steps)
    return steps


def add_listed_pull_requests(db, steps):
    """Give each step that is a merge list the pull requests of its mission it links, settled ones too, so the last one open stays in it."""
    missions = {row["session_id"]: row["mission_id"] for row in db.execute("SELECT session_id, mission_id FROM mission_members")}
    rows = db.execute("SELECT id, session_id, url, outcome FROM entries WHERE kind = 'pr' ORDER BY resolved_at IS NULL, id") if steps else []
    opened = {row["url"]: row for row in rows}.values()
    for step in steps:
        sessions = {waiter["session_id"] for waiter in step["waiters"]}
        places, text = {missions.get(session, session) for session in sessions}, f"{step['text']}\n{step['options']['how']}"
        linked = [
            (link.start(), {"id": row["id"], "url": row["url"], "outcome": row["outcome"]}) for row in opened
            if missions.get(row["session_id"], row["session_id"]) in places and (link := re.search(rf"{re.escape(row['url'])}(?!\d)", text))
        ]
        step["pull_requests"] = [listed for _, listed in sorted(linked, key=lambda found: found[0])] if len(linked) >= MERGE_LIST_SIZE else []


PULL_REQUEST_TURN_ENDED = (
    "EXISTS (SELECT 1 FROM entries AS later WHERE later.session_id = entries.session_id"
    " AND later.kind IN ('report', 'question') AND later.id > entries.id) AS turn_ended"
)


def check_ready(pull_request, ship):
    """Whether a pull request waits on you: its ship left, or its Review line is filled in and the turn that opened it is over."""
    return not ship or bool(pull_request["reviewed_at"] and (pull_request["turn_ended"] or not check_in_turn(ship)))


def list_messages(db, ships, ended=()):
    """What waits on you: hails, steps and then docking requests with the longest wait first, then reports, newest first; and apart from
    them the pull requests an open step lists to merge, which wait on you there, and those that don't wait on you yet: their Review line
    isn't filled in, or their ship is still in the turn that opened them. One that needs you for its own reason stays among the messages.

    A ship that ended on a mission still shown keeps its pull requests there, whatever their Review line, until they merge or close, and its
    reports until you read them."""
    rows = db.execute(
        f"SELECT *, {PULL_REQUEST_TURN_ENDED}"
        " FROM entries WHERE resolved_at IS NULL AND kind NOT IN ('step', 'checklist') AND (kind != 'worker' OR outcome = 'waiting') ORDER BY created_at, id"
    ).fetchall()
    reviewed = {row["url"]: row["reviewed_at"] for row in rows if row["kind"] == "pr"}
    steps = list_steps_to_show(db)
    in_steps = {pull_request["id"] for step in steps for pull_request in step["pull_requests"]}
    hails, pull_requests, listed, unlisted, reports = [], [], [], [], []
    for row in rows:
        ship = ships.get(row["session_id"])
        if not ship and not (row["kind"] in ("pr", "report") and row["session_id"] in ended):
            continue
        if row["kind"] == "report":
            reports.insert(0, {**describe_message(row), "update": check_update(row, reviewed)})
        elif row["kind"] != "pr":
            hails.append(describe_message(row))
        else:
            held, used = check_comments_held(row, list_untold_comments(db, row["id"])), check_fixes_used(row)
            pull_request = {**describe_message(row), "comments_held": held, "fixes_used": used}
            ready = check_ready(row, ship)
            if row["id"] in in_steps and not (ready and (held or used)):
                listed.append({**pull_request, "words": list_words(db, row)})
            elif ready:
                pull_requests.append({**pull_request, "words": list_words(db, row)})
            else:
                unlisted.append(pull_request)
    return hails + steps + pull_requests + reports, listed, unlisted


def check_update(report, reviewed):
    options = json.loads(report["options"] or "{}")
    started = report["turn_started_at"] or 0
    if not options.get("pull_requests"):
        return False
    return "order" in options or "fix" in options or any((reviewed.get(url) or 0) > started for url in options["pull_requests"])


def list_pages(db, session_id):
    rows = db.execute("SELECT url, title, updated_at FROM pages WHERE session_id = ? ORDER BY updated_at DESC", (session_id,))
    return [dict(row) for row in rows]


def describe_ship(ship, messages, pages, mission_id, workers):
    state = choose_state(ship, {message["kind"] for message in messages})
    waits = [message["created_at"] for message in messages if message["kind"] in WAITING_KINDS.get(state, ())]
    return {
        "session_id": ship["session_id"], "name": ship["name"] or ship["session_id"][:8], "repo": ship["repo"] or "unknown",
        "state": state, "since": min(waits, default=ship["status_since"]), "orders": strip_markdown(ship["last_order"] or ""),
        "in_turn": check_in_turn(ship), "pages": pages,
        "working_on": strip_markdown(ship["working_on"] or ""), "background": [task.get("description") or task.get("type") for task in json.loads(ship["background"] or "[]")], "mission": mission_id, "worker": ship["session_id"] in workers,
        "session_kind": ship["session_kind"], "runtime": ship["runtime"], "parked": bool(ship["parked"]), "start_error": ship["start_error"],
    }


def read_fleet(db):
    rows = {row["session_id"]: row for row in db.execute("SELECT * FROM ships WHERE status != 'left' ORDER BY rowid")}
    missions, ended_missions = list_shown_missions(db) + list_starting_missions(db), list_ended_missions(db) + list_ended_lone_ships(db)
    messages, listed, unlisted = list_messages(db, rows, {ship["session_id"] for mission in [*missions, *ended_missions] for ship in mission.get("ended", [])})
    mission_ids = {session_id: mission["id"] for mission in missions for session_id in mission["ships"]}
    workers = {row["session_id"] for row in db.execute("SELECT session_id FROM workers")}
    ships = [
        describe_ship(row, [message for message in messages if message["session_id"] == session_id], list_pages(db, session_id), mission_ids.get(session_id), workers)
        for session_id, row in rows.items()
    ]
    return {
        "ships": ships, "messages": messages, "step_pull_requests": listed, "unlisted_pull_requests": unlisted, "missions": missions, "ended_missions": ended_missions,
        "checklists": [dict(row) for row in db.execute("SELECT id, session_id, url, json_extract(options, '$.mission') AS mission FROM entries WHERE kind = 'checklist' AND resolved_at IS NULL ORDER BY id")],
    }


def pin_checklist(db, session_id, url, mission_id):
    # The pin keeps its mission, since the release comes after the session that pinned it has left.
    if db.execute("SELECT 1 FROM entries WHERE kind = 'checklist' AND session_id = ? AND url = ? AND resolved_at IS NULL", (session_id, url)).fetchone():
        return False
    add_entry(db, session_id, "checklist", url, options={"mission": mission_id}, url=url)
    return True


def close_checklist(db, url):
    return db.execute("UPDATE entries SET resolved_at = ? WHERE kind = 'checklist' AND url = ? AND resolved_at IS NULL", (time.time(), url)).rowcount


def read_ship(db, session_id):
    return db.execute("SELECT * FROM ships WHERE session_id = ? AND status != 'left'", (session_id,)).fetchone()


def read_sent_back(db, session_id):
    """The reply that went back to the ship, until it opens a picker or its turn ends; empty when a report already has it."""
    ship = read_ship(db, session_id)
    return ship["sent_back"] if ship else None


def check_steps_used(db, session_id):
    """Whether the ship ran the `agentfleet` command in its current turn, or waits on a step that its reply may name."""
    ship = read_ship(db, session_id)
    return bool(ship and ship["used_steps"]) or bool(db.execute(
        "SELECT 1 FROM step_waiters JOIN entries ON entries.id = step_id WHERE step_waiters.session_id = ? AND resolved_at IS NULL", (session_id,),
    ).fetchone())


def check_orders_hook(db, session_id, hook_id):
    # A ship marked as left still counts: one list of sessions can miss it.
    return bool(db.execute("SELECT 1 FROM ships WHERE session_id = ? AND orders_hook = ?", (session_id, hook_id)).fetchone())


def check_between_turns(db, session_id):
    ship = read_ship(db, session_id)
    return bool(ship and not check_in_turn(ship))


def list_updated_ships(db, since):
    return {row["session_id"] for row in db.execute("SELECT session_id FROM ships WHERE updated_at > ?", (since,))}


def check_ship_running(db, session_id):
    return read_ship(db, session_id) is not None


def read_last_report(db, session_id):
    row = db.execute("SELECT text FROM entries WHERE session_id = ? AND kind = 'report' ORDER BY id DESC LIMIT 1", (session_id,)).fetchone()
    return row["text"] if row else None


# Steps only you can do

# The waiters no hook can tell of a change to their step.
UNREACHABLE_WAITER = "session_id NOT IN (SELECT session_id FROM ships WHERE status != 'left' AND orders_hook IS NOT NULL)"


def find_session_repo(db, session_id, cwd):
    ship = db.execute("SELECT repo FROM ships WHERE session_id = ?", (session_id,)).fetchone()
    repo = ship["repo"] if ship and ship["repo"] is not None else name_repo(cwd)
    return repo or "unknown"


def list_open_steps(db):
    """Every open step, oldest first, with the ships that wait on it and its edits."""
    rows = db.execute(
        "SELECT entries.*, COALESCE(ships.name, substr(entries.session_id, 1, 8)) AS ship FROM entries LEFT JOIN ships USING (session_id)"
        " WHERE kind = 'step' AND resolved_at IS NULL ORDER BY created_at, entries.id"
    ).fetchall()
    waiters = db.execute(
        "SELECT step_id, step_waiters.session_id, COALESCE(ships.name, substr(step_waiters.session_id, 1, 8)) AS ship,"
        " COALESCE(ships.status != 'left', 0) AS running, COALESCE(ships.status != 'left' AND ships.orders_hook IS NOT NULL, 0) AS listening"
        " FROM step_waiters JOIN entries ON entries.id = step_id LEFT JOIN ships ON ships.session_id = step_waiters.session_id"
        " WHERE entries.resolved_at IS NULL ORDER BY joined_at, step_waiters.rowid"
    ).fetchall()
    edits = db.execute(
        "SELECT step_edits.*, COALESCE(ships.name, substr(session_id, 1, 8)) AS ship FROM step_edits LEFT JOIN ships USING (session_id)"
        " WHERE step_id IN (SELECT id FROM entries WHERE kind = 'step' AND resolved_at IS NULL) ORDER BY step_edits.rowid"
    ).fetchall()
    return [
        {**describe_message(row), "waiters": [
            {"session_id": waiter["session_id"], "ship": waiter["ship"], "running": bool(waiter["running"]), "listening": bool(waiter["listening"])}
            for waiter in waiters if waiter["step_id"] == row["id"]
        ], "edits": [
            {"ship": edit["ship"], "parts": json.loads(edit["parts"]), "reason": edit["reason"], "edited_at": edit["edited_at"]}
            for edit in edits if edit["step_id"] == row["id"]
        ]}
        for row in rows
    ]


def file_step(db, session_id, place, title, options):
    """File a step, or join the open one with its title and give it your text; a title you dismissed stays dismissed."""
    title = " ".join(title.split())
    last = db.execute(
        "SELECT * FROM entries WHERE kind = 'step' AND repo = ? AND text = ? COLLATE NOCASE ORDER BY resolved_at IS NULL DESC, id DESC",
        (place, title),
    ).fetchone()
    if last and last["outcome"] == "dismissed":
        return "dismissed", last
    if last and last["resolved_at"] is None:
        db.execute("UPDATE entries SET session_id = ?, text = ? WHERE id = ?", (session_id, title, last["id"]))
        add_waiter(db, last, session_id)
        edit_step(db, session_id, find_open_step(db, last["id"]), options)
        return "joined", last
    db.execute(
        "INSERT INTO entries (session_id, kind, text, options, repo, created_at) VALUES (?, 'step', ?, ?, ?, ?)",
        (session_id, title, json.dumps(options), place, time.time()),
    )
    step = db.execute("SELECT * FROM entries WHERE id = last_insert_rowid()").fetchone()
    add_waiter(db, step, session_id)
    return "filed", step


def add_waiter(db, step, session_id):
    now = time.time()
    db.execute("INSERT OR IGNORE INTO step_waiters (step_id, session_id, joined_at) VALUES (?, ?, ?)", (step["id"], session_id, now))
    # Waiting on the newest filing, the ship needs no check of an earlier one.
    db.execute(
        "UPDATE step_waiters SET told_at = ? WHERE session_id = ? AND told_at IS NULL"
        " AND step_id IN (SELECT id FROM entries WHERE kind = 'step' AND repo = ? AND text = ? COLLATE NOCASE AND resolved_at IS NOT NULL)",
        (now, session_id, step["repo"], step["text"]),
    )


def join_step(db, session_id, step_id):
    step = db.execute("SELECT * FROM entries WHERE id = ? AND kind = 'step'", (step_id,)).fetchone()
    if step and step["outcome"] == "dismissed":
        return "dismissed", step
    if not step or step["resolved_at"] is not None:
        return "missing", step
    add_waiter(db, step, session_id)
    return "joined", step


def leave_step(db, session_id, step_id, reason):
    """Take the ship off an open step; the last ship to leave closes it."""
    if not find_open_step(db, step_id):
        return "missing"
    if not db.execute("DELETE FROM step_waiters WHERE step_id = ? AND session_id = ?", (step_id, session_id)).rowcount:
        return "not waiting"
    if db.execute("SELECT 1 FROM step_waiters WHERE step_id = ?", (step_id,)).fetchone():
        return "left"
    settle_step(db, step_id, f"closed: {reason}", session_id)
    return "closed"


def edit_step(db, session_id, step, changes, reason=None):
    """Change an open step's title, how or check; with a reason, each other ship waiting on it is told, unless no hook of it waits for orders."""
    old = {"title": step["text"], **step["options"]}
    new = {**old, **changes}
    parts = [part for part in new if new[part] != old[part]]
    if not parts:
        return "unchanged", step
    holder = db.execute(
        "SELECT * FROM entries WHERE kind = 'step' AND resolved_at IS NULL AND repo = ? AND text = ? COLLATE NOCASE AND id != ?",
        (step["repo"], new["title"], step["id"]),
    ).fetchone()
    if holder:
        return "title taken", holder
    now = time.time()
    db.execute("UPDATE entries SET text = ?, options = ? WHERE id = ?", (new["title"], json.dumps({"how": new["how"], "check": new["check"]}), step["id"]))
    db.execute(
        "INSERT INTO step_edits (step_id, session_id, parts, reason, edited_at) VALUES (?, ?, ?, ?, ?)",
        (step["id"], session_id, json.dumps(parts), reason, now),
    )
    db.execute(
        f"UPDATE step_waiters SET edit_told_at = ? WHERE step_id = ? AND (session_id = ? OR {UNREACHABLE_WAITER})", (now, step["id"], session_id),
    )
    return "edited", step


def find_open_step(db, step_id):
    return next((step for step in list_open_steps(db) if step["id"] == step_id), None)


def find_settled_step(db, step_id):
    return db.execute("SELECT * FROM entries WHERE id = ? AND kind = 'step' AND resolved_at IS NOT NULL AND outcome IS NOT NULL", (step_id,)).fetchone()


def describe_order_subject(db, entry_id):
    """The line an order typed on a card starts with: the step, the ship's pull request or refused call, or its report or question by its row's title."""
    if step := find_open_step(db, entry_id):
        return f'About step {entry_id}, "{step["text"]}":'
    row = db.execute("SELECT * FROM entries WHERE id = ?", (entry_id,)).fetchone()
    if row and row["kind"] == "pr":
        return f"About your pull request {row['url']}:"
    if row and row["kind"] in ("report", "question"):
        return f'About your {row["kind"]} "{describe_message(row)["title"]}":'
    if row and row["kind"] == "refusal":
        return f'About the call auto mode refused, "{json.loads(row["options"])["call"]}":'
    return None


def settle_step(db, step_id, outcome, session_id=None):
    """Settle an open step; each other ship waiting on it is told, unless no hook of it waits for orders."""
    now = time.time()
    db.execute("UPDATE entries SET resolved_at = ?, outcome = ? WHERE id = ?", (now, outcome, step_id))
    db.execute(
        f"UPDATE step_waiters SET told_at = ? WHERE step_id = ? AND told_at IS NULL AND (session_id IS ? OR {UNREACHABLE_WAITER})",
        (now, step_id, session_id),
    )


def mark_step_told(db, session_id, step_id):
    told = db.execute("UPDATE step_waiters SET told_at = ? WHERE step_id = ? AND session_id = ? AND told_at IS NULL", (time.time(), step_id, session_id))
    return told.rowcount > 0


def mark_step_edit_told(db, session_id, step_id):
    told = db.execute("UPDATE step_waiters SET edit_told_at = ? WHERE step_id = ? AND session_id = ?", (time.time(), step_id, session_id))
    return told.rowcount > 0


def list_untold_steps(db, session_id=None):
    """What ships waiting on a step have yet to hear: a check when you did it, the reason when a session closed it, and while it is open,
    with no outcome, why sessions edited it."""
    edits = db.execute(
        "SELECT step_id, step_waiters.session_id, entries.text AS title, entries.options, NULL AS outcome,"
        " COALESCE(ships.name, substr(step_waiters.session_id, 1, 8)) AS ship, MAX(edited_at) < COALESCE(ships.orders_returned_at, 0) AS returned,"
        " json_group_array(reason) AS reasons"
        " FROM step_waiters JOIN entries ON entries.id = step_id JOIN ships ON ships.session_id = step_waiters.session_id JOIN step_edits USING (step_id)"
        " WHERE entries.resolved_at IS NULL AND reason IS NOT NULL AND edited_at > MAX(joined_at, COALESCE(edit_told_at, 0))"
        " AND (? IS NULL OR step_waiters.session_id = ?) GROUP BY step_id, step_waiters.session_id ORDER BY MAX(edited_at), step_id", (session_id, session_id),
    ).fetchall()
    return edits + db.execute(
        "SELECT step_id, step_waiters.session_id, entries.text AS title, entries.options, entries.outcome, NULL AS reasons,"
        " COALESCE(ships.name, substr(step_waiters.session_id, 1, 8)) AS ship, entries.resolved_at < COALESCE(ships.orders_returned_at, 0) AS returned"
        " FROM step_waiters JOIN entries ON entries.id = step_id JOIN ships ON ships.session_id = step_waiters.session_id"
        " WHERE step_waiters.told_at IS NULL AND entries.resolved_at IS NOT NULL AND entries.outcome != 'dismissed'"
        " AND (? IS NULL OR step_waiters.session_id = ?) ORDER BY entries.resolved_at, step_id", (session_id, session_id),
    ).fetchall()


def check_order_starts_ship(db, order):
    """Whether an order waits for a ship whose process is gone, rather than one that will take it or never got it before it stopped."""
    ship = read_ship(db, order["session_id"])
    return bool(ship and ship["parked"] and ship["start_error"] is None and order["sent_at"] >= (ship["orders_returned_at"] or 0))


def list_ships_to_start(db):
    """The ships whose process Claude Code stopped that start again for what waits: a merged or closed pull request, a step to check or that changed, a worker's news, a lead's message or a merge step to file."""
    parked = {row["session_id"] for row in db.execute("SELECT session_id FROM ships WHERE parked AND start_error IS NULL AND status != 'left'")}
    waiting = [*list_untold_pull_requests(db), *list_untold_steps(db)]
    return parked & ({row["session_id"] for row in waiting if not row["returned"]} | {row["session_id"] for row in [*list_worker_news(db), *list_untold_tells(db)]} | set(list_merge_step_notices(db)))


def restore_untold_messages(db, session_id, taken_at, reason):
    """Undo taking the messages a failed start carried, so they wait for the next one; each lead gets what it told the ship back, with the reason."""
    for table in ("mission_notices", "step_waiters", "tells"):
        db.execute(f"UPDATE {table} SET told_at = NULL WHERE session_id = ? AND told_at >= ?", (session_id, taken_at))
    db.execute("UPDATE step_waiters SET edit_told_at = NULL WHERE session_id = ? AND edit_told_at >= ?", (session_id, taken_at))
    db.execute("UPDATE entries SET told_at = NULL WHERE session_id = ? AND kind IN ('pr', 'worker') AND told_at >= ?", (session_id, taken_at))
    db.execute(
        "UPDATE entries SET told_at = NULL WHERE kind = 'report' AND told_at >= ? AND session_id IN (SELECT members.session_id FROM mission_members AS members"
        " JOIN missions ON missions.id = mission_id WHERE lead = ?)", (taken_at, session_id),
    )
    db.execute("UPDATE workers SET merge_told_at = NULL WHERE session_id = ? AND merge_told_at >= ?", (session_id, taken_at))
    db.execute("DELETE FROM merge_step_notices WHERE session_id = ? AND told_at >= ?", (session_id, taken_at))
    return_tells(db, session_id, reason)


def take_step_message(db, session_id):
    row = next((row for row in list_untold_steps(db, session_id) if not row["returned"]), None)
    if row and not row["outcome"]:
        mark_step_edit_told(db, session_id, row["step_id"])
    elif row:
        mark_step_told(db, session_id, row["step_id"])
        # The message asks the ship to file the step again if it isn't done, so a step it filed earlier in the turn no longer counts.
        save_ship(db, session_id, used_steps=None)
    return row


def list_notice_sessions(db):
    """The ships with a notice or a check waiting in the fleet log, so a waiting hook opens the log only for them."""
    return {row["session_id"] for row in [*list_untold_pull_requests(db), *list_untold_steps(db)] if not row["returned"]} | {
        row["session_id"] for row in [*list_worker_news(db), *list_untold_tells(db), *list_ended_mission_members(db), *list_ship_notices(db)]
    } | set(list_fix_notices(db)) | set(list_merge_step_notices(db))


# Missions


STARTING_LEAD = "a lead the bridge is starting"
MISSION_QUERY = f"SELECT missions.*, COALESCE(ships.name, NULLIF(substr(lead, 1, 8), ''), '{STARTING_LEAD}') AS lead_name FROM missions LEFT JOIN ships ON ships.session_id = lead"


def find_open_mission(db, name):
    return db.execute(MISSION_QUERY + " WHERE missions.name = ? COLLATE NOCASE AND ended_at IS NULL", (name,)).fetchone()


def find_ship_mission(db, session_id):
    return db.execute(
        MISSION_QUERY + " JOIN mission_members AS members ON members.mission_id = missions.id WHERE members.session_id = ? AND ended_at IS NULL", (session_id,),
    ).fetchone()


def find_led_mission(db, session_id):
    # A lead that moved to another mission still leads its own, the newest first.
    return db.execute(MISSION_QUERY + " WHERE lead = ? AND ended_at IS NULL ORDER BY missions.id DESC", (session_id,)).fetchone()


def start_mission(db, session_id, name, leading=True):
    """Start a mission that you lead, or join the open one by that name, and return it."""
    if not find_open_mission(db, name):
        db.execute("INSERT INTO missions (name, lead, started_at) VALUES (?, ?, ?)", (name, session_id, time.time()))
    mission = find_open_mission(db, name)
    if leading:
        # A lead that runs this before the bridge ties it to its start still leads the mission it was started for.
        db.execute("UPDATE missions SET lead = ? WHERE id = ? AND lead = ''", (session_id, mission["id"]))
    join_mission(db, session_id, mission["id"])
    return find_open_mission(db, name)


def name_mission_subject(mission_id):
    return f"mission:{mission_id}"


def choose_mission_name(db, session_id):
    name = free = read_ship(db, session_id)["name"] or session_id[:8]
    number = 1
    while not free_mission_name(db, free):
        number += 1
        free = f"{name} {number}"
    return free


def free_mission_name(db, name):
    # Resuming a ship of a mission that ended today opens it again under its name, so that name is taken too.
    if db.execute("SELECT 1 FROM missions WHERE name = ? COLLATE NOCASE AND ended_at >= ?", (name, find_day_start(time.time()))).fetchone():
        return False
    return not find_open_mission(db, name)


NO_MISSION_REASON = "A Codex session can't be on a mission, since the bridge can't send it word."


def lead_own_mission(db, session_id):
    """The open mission the session leads, started now if it is on none; return it, or None and why not.

    Run it in the write that adds the first ship, so a refusal leaves no mission and two at once make one.
    """
    mission = find_ship_mission(db, session_id)
    if not mission and (mission := find_led_mission(db, session_id)):
        join_mission(db, session_id, mission["id"])
    if mission:
        return (mission, None) if mission["lead"] == session_id else (None, f"That session is on {mission['name']} now, led by {mission['lead_name']}.")
    ship = read_ship(db, session_id)
    if not ship:
        return None, "That session isn't running."
    if ship["runtime"] != "claude":
        return None, NO_MISSION_REASON
    if check_worker(db, session_id):
        return None, "That session is a worker a lead started, so it can't lead a mission."
    mission_id = db.execute(
        "INSERT INTO missions (name, lead, started_at) VALUES (?, ?, ?)", (choose_mission_name(db, session_id), session_id, time.time()),
    ).lastrowid
    # Its reports, your directions and its briefing were a mission of one's, so all of them count from the start.
    db.execute("INSERT OR REPLACE INTO mission_members (session_id, mission_id, joined_at, directions_from) VALUES (?, ?, 0, 0)", (session_id, mission_id))
    # Copied, so the session has its own back once the mission ends, and as last tried when written, since one being written now goes to the session.
    db.execute(
        "INSERT INTO briefings (session_id, day, text, sections, item_order, covered_until, written_at, tried_at)"
        " SELECT ?, day, text, sections, item_order, covered_until, written_at, written_at FROM briefings WHERE session_id = ? AND sections IS NOT NULL",
        (name_mission_subject(mission_id), session_id),
    )
    return find_led_open_mission(db, mission_id), None


def add_lead_notice(db, mission):
    add_ship_notice(
        db, mission["lead"], f'You lead the mission "{mission["name"]}" now, since the user added a ship to your session on the bridge.'
        " To hand out more of the work, run `agentfleet worker '<repo>' '<what to do>'`; to send a ship word, `agentfleet tell '<ship>' '<text>'`."
        " Once the mission's work is done, run `agentfleet mission end`.", wakes=False, mission_id=mission["id"],
    )


def add_lead_news(db, mission, text, added_at):
    """Tell a mission's lead of a ship, without waking one that hadn't heard yet that it leads when you added the ship."""
    unheard = db.execute(
        "SELECT 1 FROM ship_notices JOIN mission_members USING (session_id, mission_id) WHERE session_id = ? AND mission_id = ? AND NOT wakes"
        " AND (ship_notices.told_at IS NULL OR ship_notices.told_at >= ?)", (mission["lead"], mission["id"], added_at),
    ).fetchone()
    add_ship_notice(db, mission["lead"], text, wakes=not unheard, mission_id=mission["id"] if unheard else None)


def add_mission(db, name, repos, lead_prompt):
    """A mission the bridge starts: it has no lead until its lead's session starts and claims it."""
    folders = [repo["folder"] for repo in repos]
    mission_id = db.execute(
        "INSERT INTO missions (name, lead, repos, folders, lead_folder, lead_prompt, started_at) VALUES (?, '', ?, ?, ?, ?, ?)",
        (name, json.dumps([repo["name"] for repo in repos]), json.dumps(folders), folders[0], lead_prompt, time.time()),
    ).lastrowid
    add_start_clones(db, "lead", mission_id, repos)
    return mission_id


def take_failed_start(db, mission_id):
    """A mission whose lead didn't start, starting again; None for any other."""
    cleared = db.execute(
        "UPDATE missions SET error = NULL WHERE id = ? AND lead = '' AND ended_at IS NULL AND error IS NOT NULL AND lead_prompt IS NOT NULL", (mission_id,),
    ).rowcount
    return db.execute("SELECT * FROM missions WHERE id = ?", (mission_id,)).fetchone() if cleared else None


def claim_mission(db, session_id, mission_id):
    # Only a mission still waiting for its lead: another session can take it with `agentfleet mission` while this one starts.
    if db.execute("UPDATE missions SET lead = ? WHERE id = ? AND lead = ''", (session_id, mission_id)).rowcount:
        join_starting_session(db, session_id, mission_id)


def join_starting_session(db, session_id, mission_id):
    """Put a session the bridge started on its mission and return the mission; one that ended meanwhile takes the session with it."""
    # The session list may not have given its kind yet.
    save_ship(db, session_id, session_kind="background")
    join_mission(db, session_id, mission_id)
    mission = db.execute("SELECT * FROM missions WHERE id = ?", (mission_id,)).fetchone()
    if mission["ended_at"]:
        db.execute("UPDATE mission_members SET ending_at = ? WHERE session_id = ?", (time.time(), session_id))
    return mission


def save_session_start(db, short_id, kind, start_id):
    db.execute("INSERT OR REPLACE INTO session_starts (short_id, kind, start_id, started_at) VALUES (?, ?, ?, ?)", (short_id, kind, start_id, time.time()))


def claim_started_sessions(db):
    """Tie each session the bridge started to its mission, added ship or worker request, once a hook or the session list named it."""
    # The short id `claude --bg` prints is the start of the session's id.
    for start in db.execute("SELECT session_starts.*, session_id FROM session_starts JOIN ships ON substr(session_id, 1, length(short_id)) = short_id").fetchall():
        # The bridge and the session's hook can both be here; the one that deletes the row makes the claim.
        if db.execute("DELETE FROM session_starts WHERE short_id = ?", (start["short_id"],)).rowcount:
            {"lead": claim_mission, "ship": claim_ship_start, "worker": claim_worker}[start["kind"]](db, start["session_id"], start["start_id"])


def fail_lost_starts(db):
    """Fail each start whose session no hook and no session list named in the time a start can take."""
    for start in db.execute("SELECT * FROM session_starts WHERE started_at < ?", (time.time() - LAUNCH_SECONDS,)).fetchall():
        db.execute("DELETE FROM session_starts WHERE short_id = ?", (start["short_id"],))
        fail_session_start(
            db, start["kind"], start["start_id"],
            f"Claude Code started session {start['short_id']} but never listed it as running. Run `claude logs {start['short_id']}` to see why.",
        )


def fail_session_start(db, kind, start_id, error):
    {"lead": save_mission_error, "ship": fail_ship_start, "worker": fail_worker_request}[kind](db, start_id, error)


def save_mission_error(db, mission_id, error):
    db.execute("UPDATE missions SET error = ? WHERE id = ?", (error, mission_id))


def list_starting_missions(db):
    running = "SELECT session_id FROM mission_members JOIN ships USING (session_id) WHERE mission_id = ? AND status != 'left' ORDER BY joined_at"
    return [
        {"id": row["id"], "name": row["name"], "lead": None, "ships": [member["session_id"] for member in db.execute(running, (row["id"],))],
         "repos": json.loads(row["repos"] or "[]"), "starting": True, "started_at": row["started_at"], "error": row["error"],
         "prompt_saved": row["lead_prompt"] is not None, "cloning": list_running_clones(db, "lead", row["id"])}
        for row in db.execute("SELECT * FROM missions WHERE lead = '' AND ended_at IS NULL ORDER BY id")
    ]


def join_mission(db, session_id, mission_id):
    """A session is on one mission at a time, and its reports count toward it from when it joined.

    Your directions to it count from its start, unless it moved from another mission: those stay with that one.
    """
    db.execute(
        "INSERT INTO mission_members (session_id, mission_id, joined_at, directions_from) VALUES (?, ?, ?, 0)"
        " ON CONFLICT (session_id) DO UPDATE SET mission_id = excluded.mission_id, joined_at = excluded.joined_at,"
        " directions_from = CASE WHEN told_at IS NULL THEN excluded.joined_at ELSE 0 END, ending_at = NULL, told_at = NULL WHERE mission_id != excluded.mission_id",
        (session_id, mission_id, time.time()),
    )


def find_led_open_mission(db, mission_id):
    return db.execute(MISSION_QUERY + " WHERE missions.id = ? AND ended_at IS NULL AND lead != ''", (mission_id,)).fetchone()


def name_ship_start(db, repo):
    # A start that failed gives its number back unless a later start took a higher one, so no two ships share a name.
    names = [row["name"] for row in db.execute("SELECT name FROM ship_starts WHERE repo = ? AND error IS NULL", (repo,))]
    number = max((int(name.rsplit("-", 1)[1]) for name in names), default=0) + 1
    return f"{repo}-{number}"


def add_ship_start(db, mission_id, repo, words, prompt):
    name = name_ship_start(db, repo["name"])
    start_id = db.execute(
        "INSERT INTO ship_starts (mission_id, repo, folder, name, words, prompt, started_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (mission_id, repo["name"], repo["folder"], name, words, prompt, time.time()),
    ).lastrowid
    add_start_clones(db, "ship", start_id, [repo])
    return {"id": start_id, "name": name}


def take_failed_ship_start(db, start_id):
    """An added ship that didn't start, starting again under a free name; None for any other."""
    start = db.execute(
        "SELECT ship_starts.* FROM ship_starts JOIN missions ON missions.id = mission_id WHERE ship_starts.id = ? AND session_id IS NULL"
        " AND dismissed_at IS NULL AND ship_starts.error IS NOT NULL AND prompt IS NOT NULL AND ended_at IS NULL", (start_id,),
    ).fetchone()
    if not start:
        return None
    name = name_ship_start(db, start["repo"])
    db.execute("UPDATE ship_starts SET error = NULL, name = ?, started_at = ? WHERE id = ?", (name, time.time(), start_id))
    return {**start, "name": name}


def fail_ship_start(db, start_id, error):
    db.execute("UPDATE ship_starts SET error = ? WHERE id = ? AND session_id IS NULL", (error, start_id))


def dismiss_ship_start(db, start_id):
    return db.execute("UPDATE ship_starts SET dismissed_at = ? WHERE id = ? AND session_id IS NULL AND dismissed_at IS NULL", (time.time(), start_id)).rowcount


def list_ship_starts(db, mission_id):
    starts = db.execute(
        "SELECT id, 'ship' AS kind, name, repo, error, prompt IS NOT NULL AS prompt_saved FROM ship_starts"
        " WHERE mission_id = ? AND session_id IS NULL AND dismissed_at IS NULL"
        " UNION ALL SELECT id, 'worker', json_extract(options, '$.name'), repo, NULL, 0 FROM entries WHERE kind = 'worker' AND outcome = 'started'"
        " AND json_extract(options, '$.mission') = ? AND id IN (SELECT start_id FROM start_clones WHERE kind = 'worker') ORDER BY 1", (mission_id, mission_id),
    ).fetchall()
    return [{**start, "cloning": list_running_clones(db, start["kind"], start["id"])} for start in starts]


def claim_ship_start(db, session_id, start_id):
    db.execute("UPDATE ship_starts SET session_id = ? WHERE id = ?", (session_id, start_id))
    start = db.execute("SELECT * FROM ship_starts WHERE id = ?", (start_id,)).fetchone()
    mission = join_starting_session(db, session_id, start["mission_id"])
    if not mission["ended_at"]:
        add_lead_news(db, mission, f"The user started {start['name']} in {start['repo']} on your mission from the bridge. It reports to the user,"
                      f" and you can send it word with agentfleet tell. The user's words to it:\n{quote_lines(start['words'])}", start["started_at"])


def bring_ship(db, session_id, mission_id):
    """Move a running session onto a mission, telling it, the lead and its old lead; return why not, or None."""
    mission, ship, old = find_led_open_mission(db, mission_id), read_ship(db, session_id), find_ship_mission(db, session_id)
    led = find_led_mission(db, session_id)
    if not mission:
        return "That mission isn't open with its lead."
    if not ship:
        return "That session isn't running."
    if ship["runtime"] != "claude":
        return NO_MISSION_REASON
    name = ship["name"] or session_id[:8]
    if old and old["id"] == mission["id"]:
        return f"{name} is on {mission['name']} already."
    if led:
        return f"{name} leads {led['name']}, which would be left without its lead."
    if check_worker(db, session_id):
        return f"{name} works for {old['lead_name']}, who would lose a worker it reports to." if old else f"{name} is a worker a lead started, so it stays with that lead."
    join_mission(db, session_id, mission["id"])
    place = f"{name} ({ship['repo'] or 'unknown'})"
    left = f', and no longer on "{old["name"]}"' if old else ""
    add_ship_notice(db, session_id, f'You are on the mission "{mission["name"]}" now, led by {mission["lead_name"]}{left}.'
                    " Your reports and questions still go to the user, and the lead may send you word through the bridge.", wakes=False, mission_id=mission["id"])
    came = f' from the mission "{old["name"]}"' if old else ""
    add_lead_news(db, mission, f"The user moved {place} onto your mission{came} on the bridge. It reports to the user, and you can send it word with agentfleet tell.",
                  time.time())
    if old and old["lead"]:
        add_ship_notice(db, old["lead"], f'The user moved {place} off your mission to the mission "{mission["name"]}" on the bridge.')
    return None


def add_ship_notice(db, session_id, text, wakes=True, mission_id=None):
    db.execute(
        "INSERT INTO ship_notices (session_id, text, wakes, mission_id, created_at) VALUES (?, ?, ?, ?, ?)", (session_id, text, wakes, mission_id, time.time()),
    )


def list_ship_notices(db, session_id=None, wakes=True):
    return db.execute(
        "SELECT ship_notices.* FROM ship_notices JOIN ships USING (session_id) WHERE told_at IS NULL AND wakes = ? AND status != 'left'"
        # A line about joining a mission is out of date once the session is no longer on it open.
        " AND (ship_notices.mission_id IS NULL OR EXISTS (SELECT 1 FROM mission_members AS members JOIN missions ON missions.id = members.mission_id"
        " WHERE members.session_id = ship_notices.session_id AND members.mission_id = ship_notices.mission_id AND ended_at IS NULL))"
        " AND (? IS NULL OR session_id = ?) ORDER BY ship_notices.id", (wakes, session_id, session_id),
    ).fetchall()


def take_ship_notices(db, session_id, wakes=True):
    rows = list_ship_notices(db, session_id, wakes)
    db.executemany("UPDATE ship_notices SET told_at = ? WHERE id = ?", [(time.time(), row["id"]) for row in rows])
    return "\n\n".join(row["text"] for row in rows)


def end_mission(db, mission_id, ender=None):
    if not db.execute("UPDATE missions SET ended_at = ? WHERE id = ? AND ended_at IS NULL", (time.time(), mission_id)).rowcount:
        return False
    # A lead that moved to a mission that ended first is back on the one it leads, so this end reaches it.
    db.execute(
        "UPDATE mission_members SET mission_id = ?, told_at = NULL WHERE session_id = (SELECT lead FROM missions WHERE id = ?)"
        " AND mission_id IN (SELECT id FROM missions WHERE ended_at IS NOT NULL)", (mission_id, mission_id),
    )
    # Every member, since one missed read can mark a running session left; not a lead in a terminal that ended it, or one leading another mission.
    db.execute(
        "UPDATE mission_members SET ending_at = ? WHERE mission_id = ?"
        " AND NOT EXISTS (SELECT 1 FROM missions WHERE lead = mission_members.session_id AND ended_at IS NULL)"
        " AND (session_id != ? OR session_id IN (SELECT session_id FROM ships WHERE session_kind = 'background'))", (time.time(), mission_id, ender or ""),
    )
    # A lead in a terminal that ended its mission knows it did; one leading another open mission stays on this one until that one ends.
    db.execute(
        "UPDATE mission_members SET told_at = ? WHERE mission_id = ? AND session_id = ? AND ending_at IS NULL"
        " AND NOT EXISTS (SELECT 1 FROM missions WHERE lead = mission_members.session_id AND ended_at IS NULL)", (time.time(), mission_id, ender or ""),
    )
    return True


def reopen_mission(db, session_id):
    # Only a mission listed under Ended; one that ended before today counts as none.
    mission = db.execute(
        "SELECT missions.* FROM missions JOIN mission_members ON mission_id = missions.id WHERE session_id = ? AND ended_at >= ?", (session_id, find_day_start(time.time())),
    ).fetchone()
    if mission and (same_name := find_open_mission(db, mission["name"])):
        join_mission(db, session_id, same_name["id"])
    elif mission:
        # A terminal session still open that was told the mission ended is on no mission now; one you closed stays, with Resume.
        db.execute(
            "DELETE FROM mission_members WHERE mission_id = ? AND told_at IS NOT NULL AND session_id NOT IN (?, ?)"
            " AND session_id IN (SELECT session_id FROM ships WHERE status != 'left')", (mission["id"], mission["lead"], session_id),
        )
        db.execute("UPDATE missions SET ended_at = NULL WHERE id = ?", (mission["id"],))
        db.execute("UPDATE mission_members SET ending_at = NULL, told_at = NULL WHERE mission_id = ?", (mission["id"],))
        # Its lead left it for new work, or sits on another mission that ended; one that moved to an open mission stays there.
        db.execute(
            "INSERT INTO mission_members (session_id, mission_id, joined_at) SELECT lead, id, ? FROM missions WHERE id = ? AND lead != ''"
            " ON CONFLICT (session_id) DO UPDATE SET mission_id = excluded.mission_id, joined_at = excluded.joined_at, ending_at = NULL, told_at = NULL"
            " WHERE mission_id IN (SELECT id FROM missions WHERE ended_at IS NOT NULL)", (time.time(), mission["id"]),
        )


def list_ended_mission_members(db, session_id=None):
    return db.execute(
        "SELECT members.session_id, missions.name FROM mission_members AS members JOIN missions ON missions.id = members.mission_id JOIN ships USING (session_id)"
        " WHERE members.ending_at IS NOT NULL AND ended_at IS NOT NULL AND status != 'left' AND COALESCE(session_kind, '') != 'background'"
        " AND (? IS NULL OR members.session_id = ?)", (session_id, session_id),
    ).fetchall()


def check_mission_ending(db, session_id):
    return db.execute(
        "SELECT 1 FROM mission_members JOIN missions ON missions.id = mission_id WHERE session_id = ? AND ending_at IS NOT NULL AND ended_at IS NOT NULL", (session_id,),
    ).fetchone() is not None


def take_ended_mission(db, session_id):
    rows = list_ended_mission_members(db, session_id)
    # The session stays listed under its mission on Ended until you close its terminal or give it new work.
    if rows:
        db.execute("UPDATE mission_members SET ending_at = NULL, told_at = ? WHERE session_id = ?", (time.time(), session_id))
    return rows[0] if rows else None


def leave_ended_mission(db, session_id):
    db.execute("DELETE FROM mission_members WHERE session_id = ? AND told_at IS NOT NULL AND mission_id IN (SELECT id FROM missions WHERE ended_at IS NOT NULL)", (session_id,))


def list_missions(db, ended_since=None):
    """Every open mission with its sessions, the first to join first, then those that ended since then."""
    missions = {}
    for row in db.execute(
        f"SELECT missions.id, missions.name, lead, COALESCE(leads.name, NULLIF(substr(lead, 1, 8), ''), '{STARTING_LEAD}') AS lead_name, ended_at, members.session_id,"
        " COALESCE(ships.name, substr(members.session_id, 1, 8)) AS ship, COALESCE(ships.status, 'left') != 'left' AS running, ships.repo,"
        " ships.changes_left, ships.session_kind, members.ending_at, members.told_at,"
        " members.session_id IN (SELECT session_id FROM workers) AS worker"
        " FROM missions LEFT JOIN mission_members AS members ON members.mission_id = missions.id LEFT JOIN ships ON ships.session_id = members.session_id"
        " LEFT JOIN ships AS leads ON leads.session_id = lead WHERE ended_at IS NULL OR ended_at >= ? ORDER BY missions.id, joined_at",
        (float("inf") if ended_since is None else ended_since,),
    ):
        mission = missions.setdefault(row["id"], {key: row[key] for key in ("id", "name", "lead", "lead_name", "ended_at")} | {"members": []})
        # Its only session can have moved to another mission.
        if not row["session_id"]:
            continue
        mission["members"].append({
            "session_id": row["session_id"], "ship": row["ship"], "running": bool(row["running"]),
            "repo": row["repo"] or "unknown", "changes_left": row["changes_left"], "kind": row["session_kind"],
            "worker": bool(row["worker"]), "ending": bool(row["ending_at"] or row["told_at"]),
        })
    return list(missions.values())


def describe_ended_member(member, terminal=None):
    return {
        "session_id": member["session_id"], "name": member["ship"], "repo": member["repo"], "worker": member["worker"], "changes_left": member["changes_left"],
        "terminal": terminal,
    }


def list_shown_missions(db):
    """The open missions, each until you or its lead ends it, with its running sessions and those that ended."""
    return [
        {"id": mission["id"], "name": mission["name"], "lead": mission["lead"],
         "ships": [member["session_id"] for member in mission["members"] if member["running"]], "starting": False, "error": None,
         "ended": [describe_ended_member(member) for member in mission["members"] if not member["running"]], "starting_ships": list_ship_starts(db, mission["id"])}
        for mission in list_missions(db) if mission["lead"]
    ]


def list_ended_missions(db):
    """The missions that ended today, with the sessions that left and those still open in a terminal: Resume on a session that left opens its mission again."""
    missions = []
    for mission in list_missions(db, ended_since=find_day_start(time.time())):
        if not (mission["lead"] and mission["ended_at"]):
            continue
        listed = [
            describe_ended_member(member, None if member["kind"] == "background" else "open" if member["running"] else "closed")
            for member in mission["members"] if not member["running"] or member["kind"] != "background" and member["ending"]
        ]
        if listed:
            missions.append({"id": mission["id"], "name": mission["name"], "lead": mission["lead"], "ended_at": mission["ended_at"], "ended": listed})
    return missions


def dismiss_ship(db, session_id):
    return db.execute("UPDATE ships SET dismissed_at = ? WHERE session_id = ? AND status = 'left'", (time.time(), session_id)).rowcount


def list_ended_lone_ships(db):
    """Background sessions on no mission that stopped today or that nobody stopped, until you dismiss them, each as a mission of one:
    a terminal you closed stays unlisted. A mission that ended before today, and isn't still stopping the session, counts as none."""
    today = find_day_start(time.time())
    rows = db.execute(
        "SELECT session_id, COALESCE(name, substr(session_id, 1, 8)) AS ship, COALESCE(repo, 'unknown') AS repo, 0 AS worker, changes_left, status_since FROM ships"
        " WHERE status = 'left' AND session_kind = 'background' AND dismissed_at IS NULL AND (status_since >= ? OR expected_stop_at IS NULL)"
        " AND session_id NOT IN (SELECT session_id FROM mission_members JOIN missions ON missions.id = mission_id"
        " WHERE ending_at IS NOT NULL OR ended_at IS NULL OR ended_at >= ?) ORDER BY status_since", (today, today),
    )
    return [
        {"id": f"s{row['session_id']}", "name": row["ship"], "lead": None, "lone": True, "ended_at": row["status_since"], "ended": [describe_ended_member(row)]}
        for row in rows
    ]


def find_day_start(now):
    day = time.localtime(now)
    return time.mktime((day.tm_year, day.tm_mon, day.tm_mday, 0, 0, 0, 0, 0, -1))


# Repos on GitHub and their clones on this Mac

def save_github_repos(db, repos, problem):
    """Keep GitHub's list, or the last one with why there is no newer."""
    if repos is not None:
        db.execute("DELETE FROM github_repos")
        db.executemany("INSERT OR REPLACE INTO github_repos (repo, pushed_at) VALUES (?, ?)", repos)
    db.execute(
        "INSERT INTO github_reads (id, read_at, problem) VALUES (1, ?, ?)"
        " ON CONFLICT (id) DO UPDATE SET read_at = COALESCE(excluded.read_at, read_at), problem = excluded.problem", (time.time() if repos is not None else None, problem),
    )


def read_github_state(db):
    row = db.execute("SELECT read_at, problem FROM github_reads").fetchone()
    return dict(row) if row else {"read_at": None, "problem": None}


def list_clones(db):
    return {row["folder"]: row for row in db.execute("SELECT * FROM clones")}


def save_clones(db, found, gone=()):
    db.executemany("INSERT OR REPLACE INTO clones (folder, repo, changed_at) VALUES (?, ?, ?)", found)
    db.executemany("DELETE FROM clones WHERE folder = ?", [(folder,) for folder in gone])


def count_clone_parents(db):
    """Each folder that holds clones of GitHub repos, with how many, the most first."""
    clones = sorted(folder for folder, row in list_clones(db).items() if row["repo"] and check_repo_folder(folder))
    # A clone named main sits in a folder named for its repo, so its neighbors are one level up.
    return Counter(os.path.dirname(folder.removesuffix("/main")) for folder in clones).most_common()


def read_saved_folder(db):
    saved = db.execute("SELECT value FROM settings WHERE name = 'clone_folder'").fetchone()
    return saved and saved["value"]


def read_clone_folder(db):
    """Where missing repos are cloned: the folder you set, else the one that holds most clones."""
    return read_saved_folder(db) or next((parent for parent, _ in count_clone_parents(db)), os.path.expanduser("~/projects"))


def save_clone_folder(db, typed):
    """Save the folder you typed, or return why not; it can be one the first clone makes."""
    if not (typed == "~" or typed.startswith(("/", "~/"))) or not typed.isprintable():
        return "Start the folder with / or ~/, such as ~/code."
    folder = nearest = os.path.normpath(os.path.expanduser(typed))
    while not os.path.lexists(nearest):
        nearest = os.path.dirname(nearest)
    if not os.path.isdir(nearest) or not os.access(nearest, os.W_OK | os.X_OK):
        return f"The bridge can't make clones there: {shorten_path(nearest)} isn't a folder it can write to."
    # A link, or another case on a Mac's disk, would list each clone there twice.
    folder = next((parent for parent, _ in count_clone_parents(db) if os.path.isdir(folder) and os.path.isdir(parent) and os.path.samefile(parent, folder)), folder)
    db.execute("INSERT OR REPLACE INTO settings (name, value) VALUES ('clone_folder', ?)", (folder,))
    return None


def shorten_path(path):
    home = os.path.expanduser("~")
    return "~" + path[len(home):] if (path + "/").startswith(home + "/") else path


def describe_clone_folder(db):
    folder = read_clone_folder(db)
    parents = [{"folder": shorten_path(parent), "clones": count} for parent, count in count_clone_parents(db)]
    return {"folder": shorten_path(folder), "exists": os.path.isdir(folder), "parents": parents}


def save_agent_usage(db, agent, windows, problem):
    """Keep what the agent's program said, and when it last said how much is used, which shows you were signed in."""
    now = time.time()
    db.execute(
        "INSERT INTO agent_usage (agent, windows, problem, read_at, tried_at) VALUES (?, ?, ?, ?, ?) ON CONFLICT (agent) DO UPDATE SET"
        " windows = excluded.windows, problem = excluded.problem, read_at = COALESCE(excluded.read_at, read_at), tried_at = excluded.tried_at",
        (agent, windows and json.dumps(windows), problem, now if windows else None, now),
    )


def list_agent_usage(db):
    rows = db.execute("SELECT * FROM agent_usage")
    return {row["agent"]: {"windows": json.loads(row["windows"] or "null"), **{key: row[key] for key in ("problem", "read_at", "tried_at")}} for row in rows}


def list_repos(db):
    """GitHub's repos, the last used first and then the last pushed to: each with its clone, or the free folder Start clones it into."""
    listed, used = db.execute("SELECT * FROM github_repos").fetchall(), list_used_folders(db)
    clones = [(row["repo"], folder) for folder, row in list_clones(db).items() if row["repo"] and check_repo_folder(folder)]
    # Of several clones, a worktree made beside one comes last, then the last used wins.
    clones.sort(key=lambda clone: (os.path.isdir(os.path.join(clone[1], ".git")), used.get(clone[1], 0)), reverse=True)
    parent, folders, used_at, names = read_clone_folder(db), {}, {}, Counter(row["repo"].split("/")[1].lower() for row in listed)
    for repo, folder in clones:
        folders.setdefault(repo.lower(), folder)
        used_at[repo.lower()] = max(used_at.get(repo.lower(), 0), used.get(folder, 0))
    repos = []
    for row in listed:
        owner, name = row["repo"].split("/")
        folder = folders.get(row["repo"].lower())
        cloned = folder is not None
        if not cloned:
            folder = os.path.join(parent, name)
            if names[name.lower()] > 1 or os.path.lexists(folder):
                folder = os.path.join(parent, f"{owner}-{name}")
        repos.append({
            "repo": row["repo"], "name": name_repo(folder) if cloned else os.path.basename(folder), "folder": folder, "cloned": cloned,
            "used_at": used_at.get(row["repo"].lower(), 0), "pushed_at": row["pushed_at"] or "",
        })
    return sorted(repos, key=lambda repo: (repo["used_at"], repo["pushed_at"]), reverse=True)


def find_listed_repo(db, name):
    return next((repo for repo in list_repos(db) if name and repo["repo"].lower() == name.lower()), None)


def find_worker_repos(db, text, cwd, mission):
    """The repos a lead can mean by a name, an owner/name or a path: one, none, or each of those that share the name."""
    clones, listed = list_clones(db), list_repos(db)
    known = [
        {"repo": clones[folder]["repo"] if folder in clones else None, "name": name_repo(folder), "folder": folder, "cloned": True} for folder in list_used_folders(db)
    ]
    known += [repo for repo in listed if repo["folder"] not in {used["folder"] for used in known}]
    if full := [repo for repo in known if (repo["repo"] or "").lower() == text.lower()]:
        return full[:1]
    if named := [repo for repo in known if text in (repo["name"], (repo["repo"] or "").rpartition("/")[2])]:
        own = {find_repo_folder(cwd)} | (list_mission_folders(db, mission) if mission else set())
        distinct = {(repo["repo"] or repo["folder"]).lower(): repo for repo in reversed(named)}
        return [repo for repo in named if repo["folder"] in own][:1] or list(distinct.values())
    path = os.path.join(cwd, os.path.expanduser(text))
    # A name nobody has is no path, or it would mean the repo the lead is in.
    if not (text.startswith(("/", "~", ".")) or os.path.exists(path)):
        return []
    return [repo for repo in known if repo["cloned"] and repo["folder"] == find_repo_folder(os.path.normpath(path))][:1]


def add_start_clones(db, kind, start_id, repos):
    db.executemany(
        "INSERT OR REPLACE INTO start_clones (kind, start_id, repo, folder) VALUES (?, ?, ?, ?)",
        [(kind, start_id, repo["repo"], repo["folder"]) for repo in repos if not repo["cloned"]],
    )


def list_start_clones(db, kind, start_id):
    return [dict(row) for row in db.execute("SELECT repo, folder FROM start_clones WHERE kind = ? AND start_id = ? ORDER BY rowid", (kind, start_id))]


def list_running_clones(db, kind, start_id):
    return [clone for clone in list_start_clones(db, kind, start_id) if not check_repo_folder(clone["folder"])]


def finish_start_clones(db, kind, start_id):
    db.execute("DELETE FROM start_clones WHERE kind = ? AND start_id = ?", (kind, start_id))


def check_start_open(db, kind, start_id):
    """Whether a start still goes ahead: its mission open, and the ship not dismissed."""
    return db.execute({
        "lead": "SELECT 1 FROM missions WHERE id = ? AND ended_at IS NULL AND lead = ''",
        "ship": "SELECT 1 FROM ship_starts JOIN missions ON missions.id = mission_id WHERE ship_starts.id = ? AND dismissed_at IS NULL AND ended_at IS NULL",
        "worker": "SELECT 1 FROM entries JOIN missions ON missions.id = json_extract(options, '$.mission') WHERE entries.id = ? AND ended_at IS NULL",
    }[kind], (start_id,)).fetchone() is not None


def fail_cut_off_clones(db):
    """Fail each start the last bridge stopped in the middle of, so you can try it again."""
    for start in db.execute("SELECT kind, start_id, group_concat(repo, ' and ') AS repos FROM start_clones GROUP BY kind, start_id").fetchall():
        if db.execute({
            "lead": "SELECT 1 FROM missions WHERE id = ? AND error IS NULL AND lead = ''",
            "ship": "SELECT 1 FROM ship_starts WHERE id = ? AND error IS NULL AND session_id IS NULL",
            "worker": "SELECT 1 FROM entries WHERE id = ? AND outcome = 'started'",
        }[start["kind"]], (start["start_id"],)).fetchone():
            fail_session_start(db, start["kind"], start["start_id"], f"The bridge stopped while it cloned {start['repos']}. Start it again to carry on.")


# Workers a mission's lead asks for

MAX_WORKERS = 4
GONE_REPO = "{repo} is no longer on this Mac, and GitHub doesn't list it"
# A worker the bridge started counts toward the limit before its session reaches the hooks, for as long as a start can take.
LAUNCH_SECONDS = 120


def add_worker_request(db, session_id, mission_id, repo, task):
    return db.execute(
        "INSERT INTO entries (session_id, kind, text, options, repo, created_at) VALUES (?, 'worker', ?, ?, ?, ?)",
        (session_id, task, json.dumps({"mission": mission_id, "github": repo["repo"], "folder": repo["folder"] if repo["cloned"] else None}), repo["name"], time.time()),
    ).lastrowid


def read_worker_request(db, request_id):
    row = db.execute("SELECT * FROM entries WHERE id = ? AND kind = 'worker'", (request_id,)).fetchone()
    return row and {**row, "options": json.loads(row["options"])}


def list_mission_folders(db, mission):
    running = db.execute(
        "SELECT cwd FROM mission_members JOIN ships USING (session_id) WHERE mission_id = ? AND status != 'left' AND cwd IS NOT NULL", (mission["id"],),
    )
    return set(json.loads(mission["folders"] or "[]")) | {find_repo_folder(row["cwd"]) for row in running}


def find_request_repo(db, request):
    """Where a requested worker runs: its folder while that is there, else its repo's clone or the folder it would be cloned into; None when neither is known."""
    options = json.loads(request["options"])
    folder = options.get("folder")
    # Any session can write the row, so its folder counts only when the bridge knows it under the name your card shows.
    if folder in list_used_folders(db).keys() | list_clones(db).keys() and check_repo_folder(folder) and name_repo(folder) == request["repo"]:
        return {"repo": options.get("github"), "name": request["repo"], "folder": folder, "cloned": True}
    return find_listed_repo(db, options.get("github"))


def count_lead_workers(db, lead):
    """The workers a lead asked for that run or are starting, whichever mission they are on now."""
    running = db.execute(
        "SELECT COUNT(*) FROM workers JOIN entries ON entries.id = request_id JOIN ships ON ships.session_id = workers.session_id"
        " WHERE entries.session_id = ? AND ships.status != 'left' AND NOT COALESCE(ships.parked, 0)", (lead,),
    ).fetchone()[0]
    starting = db.execute(
        "SELECT COUNT(*) FROM entries WHERE kind = 'worker' AND outcome = 'started' AND session_id = ?"
        " AND (resolved_at > ? OR id IN (SELECT start_id FROM start_clones WHERE kind = 'worker'))"
        " AND id NOT IN (SELECT request_id FROM workers)", (lead, time.time() - LAUNCH_SECONDS),
    ).fetchone()[0]
    return running + starting


def start_worker_request(db, request, mission, folder):
    """Name the worker and mark its request started; return what the bridge needs to start it."""
    number = db.execute(
        "SELECT COUNT(*) FROM entries WHERE kind = 'worker' AND json_extract(options, '$.name') IS NOT NULL AND repo = ? AND json_extract(options, '$.mission') = ?",
        (request["repo"], mission["id"]),
    ).fetchone()[0] + 1
    name = json.loads(request["options"]).get("name") or f"{request['repo']}-worker-{number}"
    db.execute(
        "UPDATE entries SET resolved_at = ?, outcome = 'started', options = json_set(options, '$.name', ?) WHERE id = ?", (time.time(), name, request["id"]),
    )
    return {"id": request["id"], "name": name, "folder": folder, "task": request["text"], "mission": mission["name"], "lead": mission["lead_name"]}


def decide_worker_requests(db):
    """Start what leads asked for within the limits and leave the rest to you as cards; return the workers to start."""
    starting = []
    for request in db.execute("SELECT * FROM entries WHERE kind = 'worker' AND outcome IS NULL AND resolved_at IS NULL ORDER BY id").fetchall():
        mission = db.execute(
            MISSION_QUERY + " WHERE missions.id = ? AND ended_at IS NULL AND lead = ?", (json.loads(request["options"]).get("mission"), request["session_id"]),
        ).fetchone()
        if mission and not check_ship_running(db, mission["lead"]):
            continue
        repo = find_request_repo(db, request)
        if not mission or not repo:
            fail_worker_request(db, request["id"], "its mission ended" if not mission else GONE_REPO.format(repo=request["repo"]))
        elif not repo["cloned"]:
            hold_worker_request(db, request["id"], f"{repo['repo']} isn't on this Mac, and Start clones it to {repo['folder']}")
        elif repo["folder"] not in list_mission_folders(db, mission) and request["repo"] not in (json.loads(mission["repos"] or "[]") if mission["folders"] is None else ()):
            hold_worker_request(db, request["id"], f"{request['repo']} isn't one of the mission's repos")
        elif count_lead_workers(db, mission["lead"]) >= MAX_WORKERS:
            hold_worker_request(db, request["id"], f"{MAX_WORKERS} workers this lead asked for already run")
        else:
            starting.append(start_worker_request(db, request, mission, repo["folder"]))
    return starting


def hold_worker_request(db, request_id, reason):
    db.execute("UPDATE entries SET outcome = 'waiting', options = json_set(options, '$.reason', ?) WHERE id = ?", (reason, request_id))


def fail_worker_request(db, request_id, error):
    # One you pressed Start for that needed a clone comes back to you, since only you can trust the new folder or start it again.
    if list_start_clones(db, "worker", request_id) and check_start_open(db, "worker", request_id):
        db.execute(
            "UPDATE entries SET resolved_at = NULL, outcome = 'waiting', told_at = NULL, options = json_set(options, '$.error', ?) WHERE id = ?", (error, request_id),
        )
        return
    db.execute(
        "UPDATE entries SET resolved_at = ?, outcome = 'failed', told_at = NULL, options = json_set(options, '$.error', ?) WHERE id = ?",
        (time.time(), error, request_id),
    )


def mark_worker_request_told(db, request):
    db.execute("UPDATE entries SET told_at = ? WHERE id = ? AND outcome = ?", (time.time(), request["id"], request["outcome"]))


def claim_worker(db, session_id, request_id):
    request = read_worker_request(db, request_id)
    db.execute("INSERT INTO workers (session_id, request_id) VALUES (?, ?)", (session_id, request_id))
    join_starting_session(db, session_id, request["options"]["mission"])


def check_worker(db, session_id):
    return db.execute("SELECT 1 FROM workers WHERE session_id = ?", (session_id,)).fetchone() is not None


def list_worker_news(db, session_id=None):
    """What each lead that waits for orders has yet to hear: its requests started, declined or failed, and its workers' reports once a turn ends."""
    listening = "ships.orders_hook IS NOT NULL AND ships.status != 'left' AND (? IS NULL OR ships.session_id = ?)"
    requests = db.execute(
        "SELECT entries.id, entries.session_id, 'request' AS kind, entries.text, entries.repo, entries.outcome, entries.options FROM entries"
        f" JOIN ships USING (session_id) WHERE kind = 'worker' AND resolved_at IS NOT NULL AND told_at IS NULL AND {listening}"
        " AND NOT (outcome = 'started' AND entries.id IN (SELECT start_id FROM start_clones WHERE kind = 'worker'))", (session_id, session_id),
    ).fetchall()
    reports = db.execute(
        "SELECT entries.id, missions.lead AS session_id, 'report' AS kind, entries.text, COALESCE(workers.name, substr(entries.session_id, 1, 8)) AS worker"
        " FROM entries JOIN mission_members AS members USING (session_id) JOIN missions ON missions.id = members.mission_id"
        " JOIN ships AS workers ON workers.session_id = entries.session_id JOIN ships ON ships.session_id = missions.lead"
        " WHERE entries.kind = 'report' AND entries.told_at IS NULL AND entries.created_at >= members.joined_at AND missions.ended_at IS NULL"
        " AND json_extract(entries.options, '$.error') IS NULL AND entries.session_id != missions.lead AND NOT COALESCE(workers.in_turn, 0)"
        f" AND entries.session_id IN (SELECT session_id FROM workers) AND {listening} ORDER BY entries.id", (session_id, session_id),
    ).fetchall()
    return [{**row, "options": json.loads(row["options"])} for row in requests] + [dict(row) for row in reports]


def take_worker_news(db, session_id):
    rows = list_worker_news(db, session_id)
    if rows:
        db.executemany("UPDATE entries SET told_at = ? WHERE id = ?", [(time.time(), row["id"]) for row in rows])
    return rows


def find_mission_ship(db, mission_id, name):
    return db.execute(
        "SELECT ships.* FROM mission_members JOIN ships USING (session_id) WHERE mission_id = ? AND status != 'left'"
        " AND (name = ? COLLATE NOCASE OR (length(?) >= 8 AND substr(session_id, 1, length(?)) = ?)) ORDER BY joined_at", (mission_id, name, name, name, name),
    ).fetchone()


def add_tell(db, session_id, sender, text):
    db.execute("INSERT INTO tells (session_id, sender, text, created_at) VALUES (?, ?, ?, ?)", (session_id, sender, text, time.time()))


def list_untold_tells(db, session_id=None):
    return db.execute(
        "SELECT tells.*, COALESCE(senders.name, substr(sender, 1, 8)) AS sender_name FROM tells JOIN ships ON ships.session_id = tells.session_id"
        " LEFT JOIN ships AS senders ON senders.session_id = sender WHERE told_at IS NULL AND ships.orders_hook IS NOT NULL AND ships.status != 'left'"
        " AND sender IN (SELECT lead FROM missions JOIN mission_members ON mission_id = missions.id"
        " WHERE mission_members.session_id = tells.session_id AND ended_at IS NULL)"
        " AND (? IS NULL OR tells.session_id = ?) ORDER BY tells.id", (session_id, session_id),
    ).fetchall()


def take_tells(db, session_id):
    rows = list_untold_tells(db, session_id)
    if rows:
        db.executemany("UPDATE tells SET told_at = ? WHERE id = ?", [(time.time(), row["id"]) for row in rows])
    return rows


def answer_worker_request(db, request_id, start):
    """Start or decline a request that waits for you; the lead hears either way. Return the worker to start, True when declined, or None."""
    request = db.execute("SELECT * FROM entries WHERE id = ? AND kind = 'worker' AND outcome = 'waiting' AND resolved_at IS NULL", (request_id,)).fetchone()
    if not request:
        return None
    if not start:
        db.execute("UPDATE entries SET resolved_at = ?, outcome = 'declined' WHERE id = ?", (time.time(), request_id))
        return True
    mission = db.execute(MISSION_QUERY + " WHERE missions.id = ? AND ended_at IS NULL", (json.loads(request["options"]).get("mission"),)).fetchone()
    repo = find_request_repo(db, request)
    if not (mission and repo):
        fail_worker_request(db, request_id, "its mission ended" if not mission else GONE_REPO.format(repo=request["repo"]))
        return None
    db.execute("UPDATE entries SET options = json_remove(options, '$.error') WHERE id = ?", (request_id,))
    add_start_clones(db, "worker", request_id, [repo])
    return start_worker_request(db, request, mission, repo["folder"])


def mark_session_ending(db, session_id):
    db.execute(
        "UPDATE mission_members SET ending_at = ? WHERE session_id = ? AND session_id IN (SELECT session_id FROM ships WHERE status != 'left')",
        (time.time(), session_id),
    )


def list_ending_sessions(db):
    """The background sessions to stop now, between turns: ended with their mission or by its lead, or workers past the turn after their last merge while nothing of theirs waits on you."""
    # A pull request that merged but whose notice the worker hasn't taken yet waits too, for the turn its notice starts.
    # So does an API error that ended its last turn, and news it hasn't taken: a step you settled or a message from its lead.
    waiting = (
        "EXISTS (SELECT 1 FROM entries WHERE entries.session_id = ships.session_id AND (resolved_at IS NULL"
        f" AND (kind IN ('pr', {', '.join('?' for _ in BLOCKING_KINDS)}) OR kind = 'report' AND json_extract(options, '$.error') IS NOT NULL)"
        " OR kind = 'pr' AND told_at IS NULL AND outcome IS NOT NULL))"
        " OR EXISTS (SELECT 1 FROM step_waiters JOIN entries ON entries.id = step_id WHERE step_waiters.session_id = ships.session_id"
        " AND (resolved_at IS NULL OR step_waiters.told_at IS NULL AND outcome != 'dismissed'))"
        " OR EXISTS (SELECT 1 FROM tells WHERE tells.session_id = ships.session_id AND tells.told_at IS NULL)"
    )
    # A turn the hooks never recorded counts as under way while Claude Code calls the session busy.
    rows = db.execute(
        "SELECT ships.session_id FROM ships LEFT JOIN mission_members AS members USING (session_id) LEFT JOIN workers USING (session_id)"
        " WHERE status != 'left' AND session_kind = 'background' AND NOT COALESCE(in_turn, status = 'working')"
        f" AND (members.ending_at IS NOT NULL OR (merge_told_at IS NOT NULL AND NOT ({waiting})))", BLOCKING_KINDS,
    ).fetchall()
    return [row["session_id"] for row in rows]
