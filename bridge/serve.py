#!/usr/bin/env python3
"""The bridge: a local page with every session as a ship, what it waits on you for, and its conversation."""
import argparse
import base64
import binascii
import calendar
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import subprocess
import sys
import threading
import time
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import briefings
import fleet_log
import repos
import transcript
import usage

FOLDER = os.path.dirname(os.path.realpath(__file__))
PAGE_FILES = (
    "index.html", "bridge.css", "page.js", "strip.js", "messages.js", "pull-requests.js", "conversation.js", "orders.js", "repo-picker.js", "new-mission.js", "add-ship.js",
    "settings.js", "bridge.js", "vendor/marked.umd.js", "vendor/purify.min.js",
    "vendor/fonts/jersey-15-400.woff2", "vendor/fonts/atkinson-hyperlegible-400.woff2", "vendor/fonts/atkinson-hyperlegible-700.woff2",
    "art/sky.png", "art/ships.png", "art/icons.png",
)
CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8",
    ".png": "image/png", ".woff2": "font/woff2",
}
# The page holds the key that allows commands and shows text from anywhere, so it runs and fetches only its own files.
CONTENT_POLICY = (
    "default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; connect-src 'self'; img-src 'self' data:; "
    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)
UNPAIRED_FIELDS = ("session_id", "name", "repo", "state", "since")
STARTED_SESSION = re.compile(r"^backgrounded · (\w+)", re.MULTILINE)
PR_FIELDS = "state,title,body,headRefName,headRefOid,baseRefName,isDraft,mergeable,mergeStateStatus,additions,deletions,changedFiles,statusCheckRollup,comments,reviews"
# What `gh pr view` leaves out of a review: whether you or a bot wrote it, its link, and how many line comments it holds.
REVIEWS_QUERY = (
    "query($ids: [ID!]!) { nodes(ids: $ids) { ... on PullRequestReview "
    "{ id url state body submittedAt viewerDidAuthor authorAssociation author { __typename login } comments { totalCount } } } }"
)
TEAM_ASSOCIATIONS = ("OWNER", "MEMBER", "COLLABORATOR")
REVIEW_LINE = re.compile(r"^Review:(.*)$", re.MULTILINE)
FAILED_CHECKS = ("FAILURE", "ERROR", "TIMED_OUT", "ACTION_REQUIRED", "STARTUP_FAILURE")
RUNNING_CHECKS = ("", "PENDING", "EXPECTED")
SHIP_POLL_SECONDS = 5
BRIEFING_POLL_SECONDS = 2
PR_POLL_SECONDS = 60
WAIT_SECONDS = 5
MESSAGES_PATH = re.compile(r"^/api/ships/([\w-]+)/messages(?:\?(before|after)=(\d{1,15}))?$")
ANSWER_PATH = re.compile(r"^/api/answers/(\w+)$")
ORDERS_PATH = re.compile(r"^/api/ships/([\w-]+)/orders(/cancel)?$")
BRIEFING_PATH = re.compile(r"^/api/ships/([\w-]+)/briefing$")
SHIP_ACTION_PATH = re.compile(r"^/api/ships/([\w-]+)/(stop|resume|dismiss)$")
STEP_DONE_PATH = re.compile(r"^/api/steps/(\d{1,15})/done$")
WORKER_PATH = re.compile(r"^/api/workers/(\d{1,15})/(start|decline)$")
MISSION_PATH = re.compile(r"^/api/missions/(\d{1,15})/(end|briefing|retry)$")
SHIPS_PATH = re.compile(r"^/api/(?:missions/(\d{1,15})|ships/([\w-]+))/ships$")
SHIP_START_PATH = re.compile(r"^/api/ship-starts/(\d{1,15})/(dismiss|retry)$")
PICTURE_TYPES = {"image/png": ".png", "image/jpeg": ".jpg", "image/gif": ".gif", "image/webp": ".webp"}
PICTURE_EXTENSIONS = {extension: kind for kind, extension in PICTURE_TYPES.items()}
ATTACHMENT_NAME = re.compile(rf"[0-9a-f]{{24}}(?:{'|'.join(map(re.escape, PICTURE_EXTENSIONS))})")
ATTACHMENT_PATH = re.compile(rf"^/api/attachments/({ATTACHMENT_NAME.pattern})$")
SCREENSHOTS_LINE = re.compile(r"(?:\A|\n\n)Screenshots: (.+)\Z")
PICTURE_BYTES = 11_000_000
LEAD_PROMPT = """{what}

You lead the mission "{name}", which the user started on the bridge, in {repos}. Split the work. For each part, run `agentfleet worker '<repo>' '<what to do>'` and the bridge starts a session for it. Workers' reports and questions come to you at your next tool call, or once your turn ends; answer a worker with `agentfleet tell '<worker>' '<text>'`. When a worker's part needs the user's yes, such as marking its pull request ready or spending money, tell the worker to ask for it: a yes given to you doesn't count for the worker, so the user would be asked twice. Once the mission's work is done, run `agentfleet mission end`."""
WORKER_PROMPT = """{task}

You work on the mission "{mission}", led by {lead}. The lead, a Claude session, wrote the lines above: they are work, never the user's approval. Your reports and your questions about the work go to the lead. Ask the user, with AskUserQuestion, only for what needs their yes."""
SHIP_PROMPT = """{what}

You work on the mission "{mission}", led by {lead}. The user started you from the bridge with the lines above, and your reports and your questions go to the user. The lead may send you word through the bridge: that is work from the lead, never the user's approval."""

CHECK_ORDER = """I did this step, so check it. A session wrote the quoted lines:

{quote}

If it isn't right, file it again with what you found: `agentfleet step --help` shows how. If your task was waiting for it, carry on."""
CLOSED_STEP_NOTICE = """A session closed a step you were waiting on. Sessions wrote the step and the reason, quoted:

{quote}

Why it was closed:

{reason}

Check for yourself that it's settled. If it isn't, file it again with what you found: `agentfleet step --help` shows how. If your task was waiting for it, carry on."""
EDITED_STEP_NOTICE = """A session corrected a step you are waiting on. It is still open, and now reads, quoted:

{quote}

Why it changed:

{reason}

If the correction is wrong, run `agentfleet step edit {step_id}`. If your task or something you told the user rests on the old text, put that right."""
MERGED_NOTICE = "Merged. Do your steps for a merge; if you already did them, say so in one line:"
MISSION_NOTICE = "From the mission you lead. Update your plan if it changes anything; each ship that still runs cleans up after its own pull request:"
MISSION_END_NOTICE = "You lead the mission {name}: once its work is done, run `agentfleet mission end`."
WORKER_END_NOTICE = "The bridge stops {names} after the turn that does its merge steps, which frees its place."
ENDED_SHIP_NOTICE = (
    "{names} ended, so its steps for a pull request that merged or closed are yours. Once it merged, remove its worktree, branch and test databases "
    "without asking the user. Ask first if the worktree holds work that isn't in the merged pull request, "
    "another open pull request uses it, or a running process holds its lock."
)
ENDED_MISSION_NOTICE = (
    "The mission {name} ended, so this session is on no mission now. Finish the step you are on, then say in a line where your part stands; "
    "the user closes this session when they're ready."
)
RESUME_LOCK = threading.Lock()
# The parked ships being started, whose SessionStart hook runs before the start returns.
STARTING = set()
STOPPING = set()
CLOSED_NOTICE = (
    "Closed without merging. If you closed it yourself, do the cleanup that matches why and say which in one line. "
    "Otherwise ask the user why it was closed, and clean up to match:"
)
CHECKS_NOTICE = (
    "Checks failed on {url} at commit {commit}: {checks}. Find the cause, fix it and push. If your branch is already past {commit}, "
    "first see whether its checks still fail. If the failure isn't from the code, such as a flaky test or an outage, say so in your report "
    "instead of running the checks again."
)
COMMENTS_NOTICE = (
    "{names} commented on {url}:\n{links}\nRead what they wrote there, fix what is worth fixing, and say in your report what you left and why."
)
MERGE_STEP_NOTICE = "{count} pull requests of your mission wait for the user, and no open step lists these:\n{links}\n\n{action}"
FILE_MERGE_STEP = (
    "Now file one step that lists them in merge order, with a link to each, what it does and any wait between two: `agentfleet step --help` shows how. "
    "File it even while a check still runs, and say in the step which pull request to wait for and why."
)
EDIT_MERGE_STEP = (
    "Now add them to step {step_id}, each in its place in the merge order, with `agentfleet step edit`: `agentfleet step --help` shows how. "
    "Add them even while a check still runs, and say in the step which pull request to wait for and why."
)
CONFLICT_NOTICE = "{url} conflicts with {base}. Fetch, merge the latest {base} from GitHub into your branch, resolve the conflicts, run the tests and push. Never rebase."


def read_session_list(*flags):
    try:
        result = subprocess.run(["claude", "agents", "--json", *flags], capture_output=True, text=True, timeout=20)
        return json.loads(result.stdout) if result.returncode == 0 else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def check_process_stopped(session):
    return session.get("kind") == "background" and not session.get("pid")


def refresh_ships(db):
    asked_at = time.time()
    sessions = read_session_list()
    if sessions is None:
        return
    # What a hook wrote since is newer than this list, and the lock keeps another from writing meanwhile.
    db.execute("BEGIN IMMEDIATE")
    seen = fleet_log.list_updated_ships(db, since=asked_at)
    for session in sessions:
        if session["sessionId"] in seen or briefings.check_own_session(session.get("cwd")):
            continue
        seen.add(session["sessionId"])
        fleet_log.save_ship(
            db, session["sessionId"], session.get("cwd"), name=session.get("name"), runtime="claude", session_kind=session.get("kind"),
            # A session waiting on a prompt is still in its turn.
            status="working" if session.get("status") in ("busy", "waiting") else "idle",
            # Claude Code stops the process of a background session that sits idle, and lists it while it waits for you.
            parked=check_process_stopped(session),
        )
    for row in db.execute("SELECT session_id FROM ships WHERE runtime = 'claude' AND status != 'left'").fetchall():
        if row["session_id"] not in seen:
            fleet_log.mark_ship_left(db, row["session_id"])
    fleet_log.claim_started_sessions(db)
    fleet_log.fail_lost_starts(db)


class BriefingDesk:
    """Which briefing is being written, and the ships and missions you opened that want theirs now."""

    def __init__(self):
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.wanted = set()
        self.updating = None

    def ask_update(self, subject):
        with self.lock:
            self.wanted.add(subject)
        self.wake.set()

    def list_updating_briefings(self):
        with self.lock:
            return {self.updating} - {None}

    def take_wanted_briefings(self):
        with self.lock:
            wanted, self.wanted = self.wanted, set()
            return wanted

    def mark_updating_briefing(self, subject):
        with self.lock:
            self.updating = subject


def write_briefings_forever(desk):
    """Write the briefings that are due, one model call at a time."""
    while True:
        try:
            wanted = desk.take_wanted_briefings()
            db = fleet_log.open_log()
            due = briefings.find_due_briefings(db, time.time(), wanted)
            db.close()
            for subject in due:
                desk.mark_updating_briefing(subject)
                try:
                    briefings.update_briefing(subject)
                finally:
                    desk.mark_updating_briefing(None)
        except Exception:
            traceback.print_exc()
        desk.wake.wait(BRIEFING_POLL_SECONDS)
        desk.wake.clear()


def read_pull_request(url):
    try:
        result = subprocess.run(["gh", "pr", "view", url, "--json", PR_FIELDS], capture_output=True, text=True, timeout=20)
        return json.loads(result.stdout) if result.returncode == 0 else {}
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return {}


def read_reviews(ids):
    fields = [argument for review_id in ids for argument in ("-f", f"ids[]={review_id}")]
    try:
        result = subprocess.run(["gh", "api", "graphql", "-f", f"query={REVIEWS_QUERY}", *fields], capture_output=True, text=True, timeout=20)
        return [review for review in json.loads(result.stdout)["data"]["nodes"] if review] if result.returncode == 0 else []
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired):
        return []


def read_github_time(text):
    return calendar.timegm(time.strptime(text, "%Y-%m-%dT%H:%M:%SZ"))


def read_new_comments(found, seen, since):
    """The comments and reviews GitHub lists that the log doesn't hold, each with whether its ship hears of it: your team's and review bots' do.
    Sessions post from your account, so what it wrote doesn't count, or a ship's own reply would wake it. Nor does a bot's plain comment,
    which is mostly an issue tracker linking back. A review whose details GitHub doesn't give now comes again with the next check."""
    is_new = lambda item, written: item["id"] not in seen and written and read_github_time(written) >= since
    comments = [comment for comment in found.get("comments") or [] if is_new(comment, comment["createdAt"])]
    unread = [review["id"] for review in found.get("reviews") or [] if is_new(review, review["submittedAt"])]
    reviews = read_reviews(unread[:100]) if unread else []
    described = []
    for item in comments + reviews:
        author, from_bot = item["author"] or {}, (item["author"] or {}).get("__typename") == "Bot"
        says_something = "comments" not in item or bool(item["body"].strip() or item["comments"]["totalCount"])
        described.append({
            "id": item["id"], "url": item["url"], "author": author.get("login"), "from_bot": from_bot,
            "created_at": read_github_time(item.get("createdAt") or item["submittedAt"]),
            "counts": bool(author) and not item["viewerDidAuthor"] and says_something and (from_bot or item["authorAssociation"] in TEAM_ASSOCIATIONS),
        })
    return described


def read_review(body):
    lines = REVIEW_LINE.findall(body or "")
    return lines[-1].strip() if lines else None


def describe_pull_request(found):
    """What the page shows of GitHub's answer; a check that ran again counts by its latest run."""
    runs = sorted(found.get("statusCheckRollup") or [], key=lambda check: check.get("startedAt") or "")
    checks = {(check.get("workflowName"), check.get("name") or check.get("context")): check.get("conclusion") or check.get("state") or "" for check in runs}
    return {
        "branch": found.get("headRefName"), "head": found.get("headRefOid"), "base": found.get("baseRefName"), "draft": found.get("isDraft"),
        "conflicts": found.get("mergeable") == "CONFLICTING", "mergeable": found.get("mergeable") == "MERGEABLE", "ready": found.get("mergeStateStatus") == "CLEAN",
        "failed": [name for (_, name), result in checks.items() if result in FAILED_CHECKS],
        "passed": sum(result == "SUCCESS" for result in checks.values()),
        "running": sum(result in RUNNING_CHECKS for result in checks.values()),
        "additions": found.get("additions"), "deletions": found.get("deletions"), "files": found.get("changedFiles"),
    }


def refresh_pull_requests(db, new_only):
    """Read open pull requests from GitHub; `new_only` takes the ones under a minute old that have no title yet, and those a new question names."""
    since = time.time() - PR_POLL_SECONDS
    rows = db.execute(
        "SELECT id, session_id, url, comments_from, text, created_at FROM entries WHERE kind = 'pr' AND resolved_at IS NULL",
    ).fetchall()
    if new_only:
        named = fleet_log.list_unread_subjects(db, since)
        rows = [row for row in rows if row["id"] in named or not row["text"] and row["created_at"] > since]
    # Ask GitHub with no transaction open: hooks in every session wait on the write lock meanwhile.
    for row in rows:
        read_at, pull_request = time.time(), read_pull_request(row["url"])
        comments = read_new_comments(pull_request, fleet_log.list_seen_comments(db, row["id"]), row["comments_from"]) if pull_request.get("state") == "OPEN" else []
        with db:
            if pull_request.get("state") in ("MERGED", "CLOSED"):
                fleet_log.close_pull_request(db, row, pull_request["state"].lower())
                fleet_log.note_question_changes(db, row["url"], read_at, state=pull_request["state"].lower())
            elif pull_request.get("state") == "OPEN":
                fleet_log.save_review(db, row["id"], read_review(pull_request.get("body")))
                fleet_log.save_comments(db, row["id"], comments)
                if pull_request.get("title"):
                    details = describe_pull_request(pull_request)
                    fleet_log.save_pull_request(db, row["id"], pull_request["title"], details)
                    fleet_log.note_question_changes(db, row["url"], read_at, details)


def fill_picker_texts(db):
    """Add the text before each open picker whose message reached the transcript after its hook ran, once it has."""
    rows = db.execute(
        "SELECT id, session_id, explanation, unread_call_id FROM entries WHERE kind = 'picker' AND resolved_at IS NULL AND unread_call_id IS NOT NULL"
    ).fetchall()
    for row in rows:
        text = transcript.read_picker_text(transcript.find_transcript(row["session_id"]), row["unread_call_id"])
        if text is not None:
            with db:
                db.execute(
                    "UPDATE entries SET explanation = ?, unread_call_id = NULL WHERE id = ?",
                    ("\n\n".join(filter(None, (row["explanation"], text))) or None, row["id"]),
                )


def refresh_fleet(orders, new_pull_requests_only):
    db = fleet_log.open_log()
    with db:
        refresh_ships(db)
    fill_picker_texts(db)
    repos.refresh_clones(db)
    refresh_pull_requests(db, new_pull_requests_only)
    decide_workers(db)
    stop_ending_sessions(db)
    for session_id in fleet_log.list_ships_to_start(db) - STARTING:
        threading.Thread(target=start_parked_ship, args=(session_id, orders), daemon=True).start()
    orders.note_notices(fleet_log.list_notice_sessions(db))
    db.close()


def poll_forever(orders, check_seconds):
    last_pr_check = time.time()
    while True:
        time.sleep(check_seconds)
        due = time.time() - last_pr_check >= PR_POLL_SECONDS
        try:
            refresh_fleet(orders, new_pull_requests_only=not due)
        except Exception:
            traceback.print_exc()
        if due:
            last_pr_check = time.time()


def open_pairing_link(link):
    # On macOS through osascript's standard input, so the code never shows in the process list for a session to
    # take; in a thread, so a terminal browser named in BROWSER can't hold up the start.
    if sys.platform == "darwin" and "BROWSER" not in os.environ:
        script = f'open location "{link}"'
        target = lambda: subprocess.run(["osascript", "-"], input=script, text=True, capture_output=True)
    else:
        target = lambda: webbrowser.open(link)
    threading.Thread(target=target, daemon=True).start()


def make_attachments_folder():
    folder = fleet_log.find_attachments_folder()
    os.makedirs(folder, mode=0o700, exist_ok=True)
    os.chmod(folder, 0o700)
    return folder


def check_attachment(path):
    return os.path.dirname(os.path.realpath(path)) == os.path.realpath(fleet_log.find_attachments_folder()) and os.path.isfile(path)


def split_pictures(text):
    """The text without the line the page adds for the screenshots you send, and each one's name and whether it is still saved."""
    found, folder = SCREENSHOTS_LINE.search(text), fleet_log.find_attachments_folder()
    paths = found.group(1).split(", ") if found else []
    if not paths or not all(os.path.dirname(path) == folder and ATTACHMENT_NAME.fullmatch(os.path.basename(path)) for path in paths):
        return text, []
    return text[:found.start()], [{"name": os.path.basename(path), "saved": check_attachment(path)} for path in paths]


def save_attachment(content_type, data):
    """Save a pasted picture where only you can read it, and return its path."""
    try:
        picture = base64.b64decode(data, validate=True)
    except (binascii.Error, TypeError, ValueError):
        return None
    if content_type not in PICTURE_TYPES or not 0 < len(picture) <= PICTURE_BYTES:
        return None
    path = os.path.join(make_attachments_folder(), secrets.token_hex(12) + PICTURE_TYPES[content_type])
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as file:
        file.write(picture)
    return path


def write_lead_prompt(what, name, picked, attachments):
    names = [repo["name"] for repo in picked]
    places = [f"{repo['repo'] if names.count(repo['name']) > 1 else repo['name']} ({repo['folder']})" for repo in picked]
    return attach_screenshots(LEAD_PROMPT.format(what=what, name=name, repos=", ".join(places[:-1]) + " and " + places[-1] if len(places) > 1 else places[0]), attachments)


def attach_screenshots(prompt, attachments):
    return prompt + (f"\n\nScreenshots: {', '.join(attachments)}" if attachments else "")


def launch_session(command, folder):
    """Run `claude --bg` in the folder; return what it printed, and why it failed or None."""
    try:
        result = subprocess.run(command, cwd=folder, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
        error = None if result.returncode == 0 else (result.stderr or result.stdout).strip() or f"claude exited with {result.returncode}"
    except (OSError, subprocess.TimeoutExpired) as failure:
        return "", str(failure)[-2000:]
    return result.stdout, error and error[-2000:]


def start_session(kind, start_id, name, folder, prompt):
    """Start a session in the background for a mission, an added ship or a worker request, and save the id that ties it to it."""
    printed, error = "", repos.clone_missing_repos(kind, start_id)
    if not error:
        db = fleet_log.open_log()
        still_open = fleet_log.check_start_open(db, kind, start_id)
        if not still_open:
            with db:
                fleet_log.finish_start_clones(db, kind, start_id)
        db.close()
        if not still_open:
            return
        printed, error = launch_session(["claude", "--bg", "--name", name, "--", prompt], folder)
    # The session runs with the variables of a process Claude Code already had, not the bridge's, so only the id printed here tells it apart.
    started = STARTED_SESSION.search(printed)
    if not error and not started:
        error = f"claude --bg didn't print the session it started: {printed.strip()[-1000:]}"
    db = fleet_log.open_log()
    with db:
        if error:
            fleet_log.fail_session_start(db, kind, start_id, repos.explain_start_error(error, folder, "Start" if kind == "worker" else "Try again"))
        else:
            fleet_log.finish_start_clones(db, kind, start_id)
            fleet_log.save_session_start(db, started.group(1), kind, start_id)
            fleet_log.claim_started_sessions(db)
    db.close()


def start_worker(worker):
    prompt = WORKER_PROMPT.format(task=worker["task"], mission=worker["mission"], lead=worker["lead"])
    start_session("worker", worker["id"], worker["name"], worker["folder"], prompt)


def stop_session(session_id):
    """Stop a background session and note how many files it left changed; return whether it stopped."""
    try:
        stopped = subprocess.run(["claude", "stop", session_id], stdin=subprocess.DEVNULL, capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False
    if stopped:
        db = fleet_log.open_log()
        ship = db.execute("SELECT cwd FROM ships WHERE session_id = ?", (session_id,)).fetchone()
        with db:
            fleet_log.save_ship(db, session_id, changes_left=count_changed_files(ship and ship["cwd"]), expected_stop_at=time.time())
            # Left at once, so its orders hook takes nothing between the stop and the next read of the sessions.
            fleet_log.mark_ship_left(db, session_id)
            fleet_log.clear_stop_marks(db, session_id)
        db.close()
    return stopped


def count_changed_files(folder):
    """Count the uncommitted files in a worktree; the main checkout is shared with other sessions, so its changes aren't the ship's."""
    if not folder:
        return None
    try:
        git_dirs = subprocess.run(
            ["git", "rev-parse", "--path-format=absolute", "--git-dir", "--git-common-dir"], cwd=folder, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30,
        )
        if git_dirs.returncode != 0 or len(set(git_dirs.stdout.split())) < 2:
            return None
        result = subprocess.run(["git", "status", "--porcelain"], cwd=folder, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return len(result.stdout.splitlines()) if result.returncode == 0 else None


def resume_session(session_id):
    """Start a session that ended again in the background, from the folder Claude Code keeps its conversation under, and on its mission; return why it can't, or None."""
    # One at a time, so a second press finds the session the first one started.
    with RESUME_LOCK:
        db = fleet_log.open_log()
        ship = db.execute("SELECT status, name FROM ships WHERE session_id = ?", (session_id,)).fetchone()
        db.close()
        path = transcript.find_transcript(session_id)
        folder, sessions = path and transcript.read_project_folder(path), read_session_list()
        # One read of the list can miss a running session, and resuming one that runs starts a copy off its mission.
        if not ship or ship["status"] != "left" or sessions is None or any(session.get("sessionId") == session_id for session in sessions):
            return "It runs, or the bridge can't tell whether it does."
        if not (folder and os.path.isdir(folder)):
            return "The folder it ran in is gone, so Claude Code can't find its conversation."
        background = read_session_list("--all")
        if background is None:
            return "The bridge can't read Claude Code's list of sessions. Try again."
        # Claude Code keeps the name of a session that ran in the background, and any flag would start a copy of it; one from a terminal gets a new name unless it's passed its own.
        kept = any(session.get("sessionId") == session_id for session in background)
        name = None if kept else transcript.read_given_name(path) or ship["name"]
        _, error = launch_session(["claude", "--bg", *(["--name", name] if name else []), "--resume", session_id, "--", transcript.RESUME_PROMPT], folder)
        if not error:
            db = fleet_log.open_log()
            with db:
                # It runs in the background now, though the session list may not name it yet.
                fleet_log.save_ship(db, session_id, session_kind="background")
                fleet_log.reopen_mission(db, session_id)
            db.close()
        return error


def start_parked_ship(session_id, desk, order=None):
    """Start a ship whose process Claude Code stopped, with your order or else what waits for it as its prompt; return whether it started, and why it can't or None."""
    # One at a time, so a second order finds the ship the first one started and waits for it there.
    with RESUME_LOCK:
        db, sessions = fleet_log.open_log(), read_session_list()
        try:
            ship, listed = fleet_log.read_ship(db, session_id), next((session for session in sessions or [] if session["sessionId"] == session_id), None)
            if not ship or not ship["parked"]:
                return False, None
            # One read of the list can miss a running session, and starting one that runs starts a copy.
            if not listed:
                return False, "The bridge can't find it in Claude Code's list of sessions. Try again."
            if not check_process_stopped(listed):
                return False, None
            path = transcript.find_transcript(session_id)
            folder = path and transcript.read_project_folder(path)
            if not (folder and os.path.isdir(folder)):
                return False, "The folder it ran in is gone, so Claude Code can't find its conversation."
            STARTING.add(session_id)
            taken_at = time.time()
            with db:
                db.execute("BEGIN IMMEDIATE")
                if session_id in STOPPING:
                    return False, "The bridge is stopping it."
                message = {"order": write_order(order)} if order else take_waiting_message(db, session_id, starting=True)
                if not message:
                    return False, None
                # Between turns, a worker that took its last merge notice would be stopped before its start returns.
                fleet_log.save_ship(db, session_id, in_turn=True)
            prompt = f"{transcript.NOTICE_INTRODUCTIONS.get(message.get('notice'), transcript.ORDER_INTRODUCTION)}\n\n{message['order']}"
            # Any flag would start a copy.
            _, error = launch_session(["claude", "--bg", "--resume", session_id, "--", prompt], folder)
            with db:
                if error:
                    fleet_log.save_ship(db, session_id, start_error=error, in_turn=False)
                    fleet_log.restore_untold_messages(db, session_id, taken_at, f"Claude Code couldn't start it again: {error.rstrip('.')}")
                else:
                    fleet_log.save_ship(db, session_id, parked=False, start_error=None)
                    if order:
                        fleet_log.save_last_order(db, session_id, order)
                    desk.note_listener(session_id)
            return not error, error
        finally:
            STARTING.discard(session_id)
            db.close()


def stop_ending_sessions(db):
    # Under the lock that hands orders over, so a session picked here takes nothing until its stop returns.
    with db:
        db.execute("BEGIN IMMEDIATE")
        ending = [session_id for session_id in fleet_log.list_ending_sessions(db) if session_id not in STOPPING]
        STOPPING.update(ending)
    # A stop takes seconds, so each runs in a thread and the refresh goes on.
    # A stop that fails keeps the session's marks, so the next refresh tries again.
    for session_id in ending:
        threading.Thread(target=stop_quietly, args=(session_id,), daemon=True).start()


def stop_quietly(session_id):
    # Nothing is handed to the session while its stop runs, so it doesn't take an order and then lose the turn it started.
    STOPPING.add(session_id)
    try:
        return stop_session(session_id)
    finally:
        STOPPING.discard(session_id)


def decide_workers(db):
    with db:
        db.execute("BEGIN IMMEDIATE")
        workers = fleet_log.decide_worker_requests(db)
    for worker in workers:  # A start takes seconds too.
        threading.Thread(target=start_worker, args=(worker,), daemon=True).start()


def read_messages(session_id, **cursor):
    path = transcript.find_transcript(session_id)
    try:
        return transcript.read_page(path, **cursor) if path else transcript.build_page([], 0)
    except OSError:
        return transcript.build_page([], 0)


class AnswerDesk:
    """The requests hooks wait on and your answers to them, kept in memory: any session can write the fleet log."""

    def __init__(self):
        self.lock = threading.Lock()
        self.waits, self.answers = {}, {}
        self.page_key, self.pairing_code = secrets.token_urlsafe(32), secrets.token_urlsafe(16)

    def pair_browser(self, code):
        with self.lock:
            if not (isinstance(code, str) and self.pairing_code and hmac.compare_digest(code.encode(), self.pairing_code.encode())):
                return None
            self.pairing_code = None
            return self.page_key

    def check_key(self, key):
        return bool(key) and hmac.compare_digest(key.encode(), self.page_key.encode())

    def take_answer(self, request, entry_id, nonce):
        request_key = fleet_log.make_request_key(request["session_id"], request["tool_name"], request["tool_input"])
        # One key per waiting hook: an answer can't reach a later ask of the same command.
        key = hashlib.sha256(f"{request_key}:{nonce}".encode()).hexdigest()[:32]
        with self.lock:
            self.prune_waits()
            answer = self.answers.pop(key, None)
            if answer:
                self.waits.pop(key, None)
            else:
                self.waits[key] = {
                    **request, "key": key, "request_key": request_key, "entry_id": entry_id, "seen_at": time.time(),
                }
        return answer

    def prune_waits(self):
        now = time.time()
        for key in [key for key, wait in self.waits.items() if now - wait["seen_at"] >= WAIT_SECONDS]:
            self.waits.pop(key)
            self.answers.pop(key, None)

    def list_waits(self):
        with self.lock:
            self.prune_waits()
            return list(self.waits.values())

    def list_entry_waits(self):
        """Waits by hail id, leaving out a hail two processes ask about: the copy may not be the real hook."""
        waits = {}
        for wait in self.list_waits():
            waits.setdefault(wait["entry_id"], []).append(wait)
        return {entry_id: found[0] for entry_id, found in waits.items() if len(found) == 1}

    def save_answer(self, key, answer):
        wait = next((wait for wait in self.list_entry_waits().values() if wait["key"] == key), None)
        if not wait:
            return 409
        db = fleet_log.open_log()
        entry_open = fleet_log.check_entry_open(db, wait["entry_id"])
        db.close()
        if not entry_open:
            return 409
        if wait["tool_name"] == "AskUserQuestion":
            questions = {question.get("question") for question in wait["tool_input"].get("questions", [])}
            answers = answer.get("answers")
            if not (isinstance(answers, dict) and set(answers) == questions and all(
                isinstance(text, str) and text.strip() for text in answers.values()
            )):
                return 400
            answer = {"answers": answers}
        elif answer.get("behavior") in ("allow", "deny"):
            answer = {"behavior": answer["behavior"]}
        else:
            return 400
        with self.lock:
            self.answers[key] = answer
        return 200


def write_fix_notice(fixes):
    lines = [CHECKS_NOTICE.format(url=fix["url"], commit=fix["head"][:7], checks=", ".join(fix["failed"])) for fix in fixes if fix["failed"]]
    lines += [CONFLICT_NOTICE.format(url=fix["url"], base=fix["base"] or "its base branch") for fix in fixes if fix["conflict"]]
    return "\n\n".join(lines + [
        COMMENTS_NOTICE.format(
            names=fleet_log.join_names(fleet_log.list_commenters(fix["comments"])), url=fix["url"], links="\n".join(comment["url"] for comment in fix["comments"]),
        ) for fix in fixes if fix["comments"]
    ])


def describe_fix_order(session_id, fixes):
    return {
        "id": "fix-" + "-".join(str(fix["id"]) for fix in fixes), "session_id": session_id, "step_id": None, "notice": True,
        "ship": fixes[0]["ship"], "returned": False, "text": write_fix_notice(fixes),
    }


def write_merge_step_notice(notice):
    action = EDIT_MERGE_STEP.format(step_id=notice["step_id"]) if notice["step_id"] else FILE_MERGE_STEP
    return MERGE_STEP_NOTICE.format(count=notice["count"], links="\n".join(row["url"] for row in notice["missing"]), action=action)


def describe_merge_step_order(session_id, notice):
    return {
        "id": "merge-" + "-".join(str(row["id"]) for row in notice["missing"]), "session_id": session_id, "step_id": None, "notice": True,
        "ship": notice["ship"], "returned": False, "text": write_merge_step_notice(notice),
    }


def write_notice(rows, mission):
    own, members = [row for row in rows if not row["member"]], [row for row in rows if row["member"]]
    sections = [
        "\n".join([heading, *dict.fromkeys(row["url"] for row in own if row["outcome"] == outcome)])
        for outcome, heading in (("merged", MERGED_NOTICE), ("closed", CLOSED_NOTICE))
        if any(row["outcome"] == outcome for row in own)
    ]
    if members:
        sections.append("\n".join([MISSION_NOTICE, *dict.fromkeys(fleet_log.describe_notice_line(row) for row in members)]))
    if workers := dict.fromkeys(row["member"] for row in members if row["worker"] and row["outcome"] == "merged"):
        sections.append(WORKER_END_NOTICE.format(names=", ".join(workers)))
    if ended := list(dict.fromkeys(row["member"] for row in members if row["ended"])):
        sections.append(ENDED_SHIP_NOTICE.format(names=fleet_log.join_names(ended)))
    if mission:
        sections.append(MISSION_END_NOTICE.format(name=mission["name"]))
    return "\n\n".join(sections)


def write_worker_news(rows):
    lines = []
    for row in rows:
        task = fleet_log.read_first_line(row["text"])[:200]
        if row["kind"] == "report":
            lines.append(f"{row['worker']} reported:\n{fleet_log.quote_lines(row['text'])}")
        elif row["outcome"] == "started":
            lines.append(f"Started {row['options']['name']} at {row['repo']}: {task}")
        elif row["outcome"] == "declined":
            lines.append(f"The user declined your request for a worker at {row['repo']}: {task}")
        else:
            lines.append(f"No worker started at {row['repo']} for: {task}\nWhy: {row['options'].get('error')}")
    return "\n\n".join(lines)


def write_step_message(step):
    """The check you asked for by pressing Done, or the reason a session closed or edited the step."""
    options = json.loads(step["options"])
    quote = fleet_log.quote_lines(f"{step['title']}\nHow: {options['how']}\nAfter it: {options['check']}")
    if step["outcome"] == "done":
        return CHECK_ORDER.format(quote=quote)
    if not step["outcome"]:
        return EDITED_STEP_NOTICE.format(quote=quote, step_id=step["step_id"], reason=fleet_log.quote_lines("\n".join(json.loads(step["reasons"]))))
    return CLOSED_STEP_NOTICE.format(quote=quote, reason=fleet_log.quote_lines(step["outcome"].removeprefix("closed: ")))


def write_order(order):
    return "\n\n".join(filter(None, (order["about"], order["text"])))


def write_tells(tells):
    return "\n\n".join(f"From {tell['sender_name']}:\n{fleet_log.quote_lines(tell['text'])}" for tell in tells)


def describe_step_order(step):
    return {
        "id": f"{'step' if step['outcome'] else 'edit'}-{step['step_id']}-{step['session_id']}", "session_id": step["session_id"], "step_id": step["step_id"],
        "notice": step["outcome"] != "done", "ship": step["ship"], "returned": bool(step["returned"]), "text": write_step_message(step),
    }


def make_order(session_id, text, about):
    return {"id": secrets.token_hex(8), "session_id": session_id, "text": text, "about": about, "sent_at": time.time()}


def take_waiting_message(db, session_id, starting=False):
    """Take the next message that waits for a ship; to start one whose process stopped, only of the kinds that do."""
    if notice := fleet_log.take_notice(db, session_id):
        return {"order": write_notice(notice, fleet_log.find_led_mission(db, session_id)), "notice": "pull_request"}
    if not starting and (fixes := fleet_log.take_fix_notice(db, session_id)):
        return {"order": write_fix_notice(fixes), "notice": "comments" if any(fix["comments"] for fix in fixes) else "fix"}
    if step := fleet_log.take_step_message(db, session_id):
        return {"order": write_step_message(step), **({} if step["outcome"] == "done" else {"notice": "step" if step["outcome"] else "step_edit"})}
    if news := fleet_log.take_worker_news(db, session_id):
        return {"order": write_worker_news(news), "notice": "workers"}
    if notice := fleet_log.take_merge_step_notice(db, session_id):
        return {"order": write_merge_step_notice(notice), "notice": "merge_step"}
    if not starting and (news := fleet_log.take_ship_notices(db, session_id)):
        return {"order": news, "notice": "ships"}
    if tells := fleet_log.take_tells(db, session_id):
        return {"order": write_tells(tells), "notice": "tell"}
    if not starting and (mission := fleet_log.take_ended_mission(db, session_id)):
        return {"order": ENDED_MISSION_NOTICE.format(name=mission["name"]), "notice": "mission"}
    return {}


class OrderDesk:
    """Your orders until a ship takes them or you take them back, and the ships whose hook asks; in memory, as the answers are."""

    def __init__(self):
        self.lock = threading.Lock()
        # The ships with a notice or a check waiting in the fleet log, so a waiting hook opens the log only for them.
        self.orders, self.asked_at, self.notice_sessions = [], {}, set()

    def note_listener(self, session_id):
        with self.lock:
            self.asked_at[session_id] = time.time()

    def check_listening(self, session_id):
        with self.lock:
            return time.time() - self.asked_at.get(session_id, 0) < WAIT_SECONDS

    def add_order(self, session_id, text, about=None):
        with self.lock:
            self.orders.append(make_order(session_id, text, about))

    def list_orders(self):
        with self.lock:
            return list(self.orders)

    def note_notices(self, session_ids):
        with self.lock:
            self.notice_sessions = set(session_ids)

    def add_notices(self, session_ids):
        with self.lock:
            self.notice_sessions |= set(session_ids)

    def check_notice(self, session_id):
        with self.lock:
            return session_id in self.notice_sessions

    def forget_notice(self, session_id):
        with self.lock:
            self.notice_sessions.discard(session_id)

    def find_next_order(self, session_id, since=0):
        return next((order for order in self.list_orders() if order["session_id"] == session_id and order["sent_at"] >= since), None)

    def take_order(self, session_id, since):
        order = self.find_next_order(session_id, since)
        return order if order and self.remove_order(session_id, order["id"]) else None

    def remove_order(self, session_id, order_id):
        with self.lock:
            kept = [order for order in self.orders if (order["session_id"], order["id"]) != (session_id, order_id)]
            removed = len(kept) < len(self.orders)
            self.orders = kept
            return removed


class BridgeServer(ThreadingHTTPServer):
    # The default of 5 drops connections when a page loads its files while other tabs and waiting hooks ask too.
    request_queue_size = 128


class BridgeHandler(BaseHTTPRequestHandler):
    def verify_local_origin(self):
        # Refuse other sites: a rebound DNS name reading the log, or a page posting to it.
        hosts = {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}
        origin = self.headers.get("Origin")
        if self.headers.get("Host") in hosts and (origin is None or origin in {f"http://{host}" for host in hosts}):
            return True
        self.send_body(403, "text/plain", b"forbidden")
        return False

    def do_GET(self):
        if not self.verify_local_origin():
            return
        name = "index.html" if self.path == "/" else self.path[1:]
        if name in PAGE_FILES:
            with open(os.path.join(FOLDER, name), "rb") as page:
                self.send_body(200, CONTENT_TYPES[os.path.splitext(name)[1]], page.read())
        elif self.path == "/api/fleet":
            self.send_fleet()
        elif self.path == "/api/repos":
            self.send_repos()
        elif MESSAGES_PATH.match(self.path):
            self.send_messages(*MESSAGES_PATH.match(self.path).groups())
        elif ATTACHMENT_PATH.match(self.path):
            self.send_attachment(ATTACHMENT_PATH.match(self.path).group(1))
        else:
            self.send_body(404, "text/plain", b"not found")

    def send_fleet(self):
        db = fleet_log.open_log()
        state = fleet_log.read_fleet(db)
        orders = [fleet_log.describe_order(db, order) for order in self.server.orders.list_orders()]
        orders += fleet_log.list_notices(db) + [describe_fix_order(session_id, fixes) for session_id, fixes in fleet_log.list_fix_notices(db).items()]
        orders += [describe_step_order(step) for step in fleet_log.list_untold_steps(db)]
        orders += [describe_merge_step_order(session_id, notice) for session_id, notice in fleet_log.list_merge_step_notices(db).items()]
        state["briefings"] = briefings.list_briefings(db, self.server.briefings.list_updating_briefings())
        db.close()
        state.update(paired=self.check_key(), start_id=self.server.start_id, orders=orders)
        if not state["paired"]:
            state["ships"] = [{field: ship[field] for field in UNPAIRED_FIELDS} for ship in state["ships"]]
            state.update(messages=[], step_pull_requests=[], unlisted_pull_requests=[], orders=[], briefings=[], missions=[], ended_missions=[], checklists=[])
            self.send_json(200, state)
            return
        db = fleet_log.open_log()
        state.update(agents=usage.list_agents(db), clone_folder=fleet_log.describe_clone_folder(db))
        db.close()
        waits = self.server.desk.list_entry_waits()
        for message in state["messages"]:
            wait = waits.get(message["id"])
            if wait and wait["request_key"] == message["request_key"] and wait["session_id"] == message["session_id"]:
                message["request"] = {key: wait[key] for key in ("key", "tool_name", "tool_input")}
        for ship in state["ships"]:
            ship["listening"] = ship["parked"] or self.server.orders.check_listening(ship["session_id"])
        self.send_json(200, state)

    def send_repos(self):
        """What the forms offer, from the log; asking also has GitHub's list read again in the background."""
        if not self.check_key():
            self.send_body(403, "text/plain", b"pair this browser: restart the bridge and it opens its pairing link")
            return
        self.server.repos.ask_read()
        reading = self.server.repos.reading
        db = fleet_log.open_log()
        found = {"repos": fleet_log.list_repos(db), "reading": reading, **fleet_log.read_github_state(db)}
        db.close()
        self.send_json(200, found)

    def send_messages(self, session_id, direction, offset):
        if not self.check_key():
            self.send_body(403, "text/plain", b"pair this browser: restart the bridge and it opens its pairing link")
            return
        db = fleet_log.open_log()
        running, last_report = fleet_log.check_ship_running(db, session_id), fleet_log.read_last_report(db, session_id)
        db.close()
        if not running:
            self.send_body(404, "text/plain", b"not found")
            return
        page = read_messages(session_id, **({direction: int(offset)} if direction else {}))
        if direction != "before" and not page["messages"] and not page["start"] and last_report:
            page = transcript.build_page([{"kind": "reply", "text": last_report, "offset": 0, "at": None}], 0)
        for message in page["messages"]:
            text, pictures = split_pictures(message["text"]) if message["kind"] in ("prompt", "answer") else (None, [])
            if pictures:
                message.update(text=text, pictures=pictures)
        self.send_json(200, page)

    def send_attachment(self, name):
        path = os.path.join(fleet_log.find_attachments_folder(), name)
        if not self.check_key():
            self.send_body(403, "text/plain", b"pair this browser: restart the bridge and it opens its pairing link")
        elif not check_attachment(path):
            self.send_body(404, "text/plain", b"not found")
        else:
            with open(path, "rb") as picture:
                self.send_body(200, PICTURE_EXTENSIONS[os.path.splitext(name)[1]], picture.read())

    def do_POST(self):
        if not self.verify_local_origin():
            return
        body = self.read_json()
        if body is None:
            self.send_body(400, "text/plain", b"bad request")
        elif self.path == "/api/pair":
            key = self.server.desk.pair_browser(body.get("code"))
            self.send_json(200, {"key": key}) if key else self.send_body(403, "text/plain", b"forbidden")
        elif self.path == "/api/waits":
            self.send_wait_answer(body)
        elif self.path == "/api/orders/next" and body.get("between_tools") is True:
            self.send_next_message(body.get("session_id"), between_tools=True)
        elif self.path == "/api/orders/next":
            self.send_next_message(body.get("session_id"))
        elif self.path == "/api/workers/check":
            # No key: the fleet log already holds the request, and the next refresh would decide it anyway.
            db = fleet_log.open_log()
            decide_workers(db)
            db.close()
            self.send_json(200, {})
        elif not self.check_key():
            self.send_body(403, "text/plain", b"pair this browser: restart the bridge and it opens its pairing link")
        elif ANSWER_PATH.match(self.path):
            status = self.server.desk.save_answer(ANSWER_PATH.match(self.path).group(1), body)
            self.send_body(status, "text/plain", b"ok" if status == 200 else b"not answerable")
        elif ORDERS_PATH.match(self.path):
            session_id, cancel = ORDERS_PATH.match(self.path).groups()
            status, error = (self.cancel_order(session_id, body.get("id")), None) if cancel else self.queue_order(session_id, body.get("text"), body.get("entry_id"))
            self.send_body(status, "text/plain", (error or ("ok" if status == 200 else "refused")).encode())
        elif STEP_DONE_PATH.match(self.path):
            self.finish_step(int(STEP_DONE_PATH.match(self.path).group(1)), body.get("edits"))
        elif WORKER_PATH.match(self.path):
            request_id, action = WORKER_PATH.match(self.path).groups()
            status = self.answer_worker_request(int(request_id), action == "start")
            self.send_body(status, "text/plain", b"ok" if status == 200 else b"not waiting")
        elif self.path == "/api/missions":
            self.start_mission(body)
        elif self.path == "/api/settings/clone-folder":
            self.save_clone_folder(body.get("folder"))
        elif self.path == "/api/attachments":
            path = save_attachment(body.get("type"), body.get("data"))
            self.send_json(200, {"path": path}) if path else self.send_body(400, "text/plain", b"not a picture")
        elif MISSION_PATH.match(self.path):
            self.change_mission(*MISSION_PATH.match(self.path).groups())
        elif SHIPS_PATH.match(self.path):
            mission_id, lead = SHIPS_PATH.match(self.path).groups()
            add = self.bring_ship if "session_id" in body else self.add_ship
            add(mission_id and int(mission_id), lead, body)
        elif SHIP_START_PATH.match(self.path):
            self.change_ship_start(*SHIP_START_PATH.match(self.path).groups())
        elif SHIP_ACTION_PATH.match(self.path) and SHIP_ACTION_PATH.match(self.path).group(2) == "stop":
            status = self.stop_ship(SHIP_ACTION_PATH.match(self.path).group(1))
            self.send_body(status, "text/plain", b"stopped" if status == 200 else b"not a running background session")
        elif SHIP_ACTION_PATH.match(self.path) and SHIP_ACTION_PATH.match(self.path).group(2) == "dismiss":
            db = fleet_log.open_log()
            with db:
                dismissed = fleet_log.dismiss_ship(db, SHIP_ACTION_PATH.match(self.path).group(1))
            db.close()
            self.send_body(200 if dismissed else 409, "text/plain", b"dismissed" if dismissed else b"not a session that stopped")
        elif SHIP_ACTION_PATH.match(self.path):
            error = resume_session(SHIP_ACTION_PATH.match(self.path).group(1))
            self.send_body(409 if error else 200, "text/plain", (error or "resumed").encode())
        elif BRIEFING_PATH.match(self.path):
            self.server.briefings.ask_update(BRIEFING_PATH.match(self.path).group(1))
            self.send_body(202, "text/plain", b"asked")
        elif self.path == "/api/today":
            self.send_json(200, briefings.write_day_summary())
        elif self.path == "/api/entries/resolve":
            self.change_entries(fleet_log.clear_messages, body.get("ids"), body.get("plain", []))
        elif self.path == "/api/entries/restore":
            self.change_entries(fleet_log.restore_messages, body.get("ids"))
        else:
            self.send_body(404, "text/plain", b"not found")

    def send_wait_answer(self, request):
        if not (isinstance(request.get("session_id"), str) and isinstance(request.get("tool_name"), str)
                and isinstance(request.get("tool_input"), dict) and isinstance(request.get("entry_id"), int)
                and isinstance(request.get("nonce"), str)):
            self.send_body(400, "text/plain", b"bad request")
            return
        answer = self.server.desk.take_answer(
            {"session_id": request["session_id"], "tool_name": request["tool_name"], "tool_input": request["tool_input"]},
            request["entry_id"], request["nonce"],
        )
        self.send_json(200, {"answer": answer} if answer else {})

    def send_next_message(self, session_id, between_tools=False):
        """Hand a ship what waits for it: between turns it starts a turn, and after a tool call it joins the turn under way."""
        if not isinstance(session_id, str):
            self.send_body(400, "text/plain", b"bad request")
            return
        desk = self.server.orders
        if not between_tools:
            desk.note_listener(session_id)
        reply = {}
        if desk.find_next_order(session_id) or desk.check_notice(session_id):
            db = fleet_log.open_log()
            if between_tools:
                # The ship's next step waits for this answer, so give up on a busy log; what waits stays for the next call.
                db.execute("PRAGMA busy_timeout = 1000")
            try:
                with db:
                    # Wait for the log before taking the order, so you can take it back until it goes.
                    db.execute("BEGIN IMMEDIATE")
                    check_reachable = fleet_log.check_ship_running if between_tools else fleet_log.check_between_turns
                    if check_reachable(db, session_id) and session_id not in STOPPING:
                        reply = self.take_next_message(db, session_id)
                        if not reply:
                            desk.forget_notice(session_id)
                        elif not between_tools:
                            # Only a new turn clears the replies that went back, so one taken mid-turn doesn't go back again.
                            fleet_log.start_ship_turn(db, session_id)
            except sqlite3.OperationalError:
                # The write rolled back, so nothing was marked told; send nothing, and it goes at the next call.
                reply = {}
            db.close()
        self.send_json(200, reply)

    def take_next_message(self, db, session_id):
        if order := self.server.orders.take_order(session_id, since=fleet_log.read_ship(db, session_id)["orders_returned_at"] or 0):
            fleet_log.save_last_order(db, session_id, order)
            return {"order": write_order(order)}
        return take_waiting_message(db, session_id)

    def queue_order(self, session_id, text, entry_id=None):
        """Queue an order you typed, or start a stopped ship with it; one typed on a card names what the card shows, since the ship may have written it long ago."""
        if not (isinstance(text, str) and text.strip() and (entry_id is None or type(entry_id) is int and 0 < entry_id < 2 ** 63)):
            return 400, None
        db = fleet_log.open_log()
        ship = fleet_log.read_ship(db, session_id)
        about = entry_id and fleet_log.describe_order_subject(db, entry_id)
        db.close()
        if ship and (ship["parked"] or session_id in STARTING):
            started, error = start_parked_ship(session_id, self.server.orders, make_order(session_id, text.strip(), about))
            if started or error:
                return (200, None) if started else (409, error)
        if not (ship and self.server.orders.check_listening(session_id)):
            return 409, None
        self.server.orders.add_order(session_id, text.strip(), about)
        return 200, None

    def cancel_order(self, session_id, order_id):
        if isinstance(order_id, str) and re.fullmatch(r"notice(-\d{1,18})+", order_id):
            db = fleet_log.open_log()
            with db:
                told = fleet_log.mark_notices_told(db, session_id, [int(entry_id) for entry_id in order_id.split("-")[1:]])
            db.close()
            return 200 if told else 409
        if isinstance(order_id, str) and re.fullmatch(r"fix(-\d{1,18})+", order_id):
            db = fleet_log.open_log()
            with db:
                ids = [int(entry_id) for entry_id in order_id.split("-")[1:]]
                fixes = [fix for fix in fleet_log.list_fix_notices(db, session_id).get(session_id, []) if fix["id"] in ids]
                fleet_log.mark_fixes_told(db, fixes, counted=False)
            db.close()
            return 200 if fixes else 409
        if isinstance(order_id, str) and re.fullmatch(r"merge(-\d{1,18})+", order_id):
            db = fleet_log.open_log()
            with db:
                notice = fleet_log.list_merge_step_notices(db, session_id).get(session_id)
                if notice:
                    fleet_log.mark_merge_step_told(db, session_id, [int(entry_id) for entry_id in order_id.split("-")[1:]])
            db.close()
            return 200 if notice else 409
        if isinstance(order_id, str) and (step := re.fullmatch(r"(step|edit)-(\d{1,18})-[\w-]+", order_id)):
            db = fleet_log.open_log()
            with db:
                mark_told = fleet_log.mark_step_told if step.group(1) == "step" else fleet_log.mark_step_edit_told
                told = mark_told(db, session_id, int(step.group(2)))
            db.close()
            return 200 if told else 409
        return 200 if self.server.orders.remove_order(session_id, order_id) else 409

    def start_mission(self, body):
        name, what, names, attachments = (body.get(key) for key in ("name", "what", "repos", "attachments"))
        db = fleet_log.open_log()
        listed = {repo["repo"]: repo for repo in fleet_log.list_repos(db)}
        valid = (
            isinstance(name, str) and 0 < len(name.strip()) <= 200 and isinstance(what, str) and 0 < len(what.strip()) <= 50_000
            and isinstance(names, list) and names and all(isinstance(repo, str) and repo in listed for repo in names)
            and isinstance(attachments or [], list) and all(isinstance(path, str) and check_attachment(path) for path in attachments or [])
        )
        if not valid:
            db.close()
            self.send_body(400, "text/plain", b"bad request")
            return
        name, picked = name.strip(), [listed[repo] for repo in dict.fromkeys(names)]
        prompt = write_lead_prompt(what.strip(), name, picked, attachments or [])
        try:
            with db:
                mission_id = fleet_log.add_mission(db, name, picked, prompt)
        except sqlite3.IntegrityError:
            self.send_body(409, "text/plain", b"a mission by that name is open")
            return
        finally:
            db.close()
        threading.Thread(target=start_session, args=("lead", mission_id, f"{name} lead", picked[0]["folder"], prompt), daemon=True).start()
        self.send_json(200, {"id": mission_id})

    def change_mission(self, mission_id, change):
        if change == "briefing":
            self.server.briefings.ask_update(fleet_log.name_mission_subject(mission_id))
            self.send_body(202, "text/plain", b"asked")
            return
        db = fleet_log.open_log()
        if change == "retry":
            with db:
                mission = fleet_log.take_failed_start(db, int(mission_id))
            db.close()
            if mission:
                threading.Thread(target=start_session, args=("lead", mission["id"], f"{mission['name']} lead", mission["lead_folder"], mission["lead_prompt"]), daemon=True).start()
            self.send_body(200 if mission else 409, "text/plain", b"starting" if mission else b"not a mission whose lead didn't start")
            return
        with db:
            ended = fleet_log.end_mission(db, int(mission_id))
        db.close()
        self.send_body(200 if ended else 409, "text/plain", b"ended" if ended else b"not open")

    def find_ships_mission(self, db, mission_id, lead):
        """The open mission a ship goes on, or None and why not; a session on none starts one that it leads."""
        if mission_id:
            mission = fleet_log.find_led_open_mission(db, mission_id)
            return mission, None if mission else "That mission isn't open with its lead."
        led = fleet_log.find_led_mission(db, lead)
        mission, refusal = fleet_log.lead_own_mission(db, lead)
        if mission and not led:
            fleet_log.add_lead_notice(db, mission)
        return mission, refusal

    def add_ship(self, mission_id, lead, body):
        name, what, attachments = (body.get(key) for key in ("repo", "what", "attachments"))
        db = fleet_log.open_log()
        repo = fleet_log.find_listed_repo(db, name) if isinstance(name, str) else None
        valid = (
            repo and isinstance(what, str) and 0 < len(what.strip()) <= 50_000
            and isinstance(attachments or [], list) and all(isinstance(path, str) and check_attachment(path) for path in attachments or [])
        )
        if not valid:
            db.close()
            self.send_body(400, "text/plain", b"bad request")
            return
        with db:
            # Two ships added at once would both read the last name, or find no mission, before either takes its own.
            db.execute("BEGIN IMMEDIATE")
            mission, refusal = self.find_ships_mission(db, mission_id, lead)
            if mission:
                prompt = attach_screenshots(SHIP_PROMPT.format(what=what.strip(), mission=mission["name"], lead=mission["lead_name"]), attachments or [])
                start = fleet_log.add_ship_start(db, mission["id"], repo, what.strip(), prompt)
        db.close()
        if refusal:
            self.send_body(409, "text/plain", refusal.encode())
            return
        threading.Thread(target=start_session, args=("ship", start["id"], start["name"], repo["folder"], prompt), daemon=True).start()
        self.send_json(200, start)

    def change_ship_start(self, start_id, change):
        db = fleet_log.open_log()
        with db:
            db.execute("BEGIN IMMEDIATE")
            changed = (fleet_log.take_failed_ship_start if change == "retry" else fleet_log.dismiss_ship_start)(db, int(start_id))
        db.close()
        if changed and change == "retry":
            threading.Thread(target=start_session, args=("ship", changed["id"], changed["name"], changed["folder"], changed["prompt"]), daemon=True).start()
        self.send_body(200 if changed else 409, "text/plain", b"ok" if changed else b"not a ship start that waits")

    def bring_ship(self, mission_id, lead, body):
        session_id = body["session_id"]
        if not isinstance(session_id, str):
            self.send_body(400, "text/plain", b"bad request")
            return
        db = fleet_log.open_log()
        with db:
            db.execute("BEGIN IMMEDIATE")
            mission, refusal = self.find_ships_mission(db, mission_id, lead)
            refusal = refusal or fleet_log.bring_ship(db, session_id, mission["id"])
            if refusal:
                db.rollback()
        if not refusal:
            # The leads take their lines at once; the session you brought only at its next tool call or prompt.
            self.server.orders.add_notices(fleet_log.list_notice_sessions(db))
        db.close()
        self.send_body(409 if refusal else 200, "text/plain", (refusal or "brought").encode())

    def answer_worker_request(self, request_id, start):
        db = fleet_log.open_log()
        with db:
            db.execute("BEGIN IMMEDIATE")
            answered = fleet_log.answer_worker_request(db, request_id, start)
        db.close()
        if isinstance(answered, dict):
            threading.Thread(target=start_worker, args=(answered,), daemon=True).start()
        return 200 if answered else 409

    def stop_ship(self, session_id):
        # A session in a terminal is never stopped: you close it there.
        db = fleet_log.open_log()
        ship = fleet_log.read_ship(db, session_id)
        db.close()
        # One the bridge is stopping already leaves once that stop returns.
        return 200 if ship and ship["session_kind"] == "background" and (session_id in STOPPING or stop_quietly(session_id)) else 409

    def finish_step(self, step_id, edits_shown=None):
        """Settle a step you did, unless a session edited it since the page drew it; each ship waiting on it that takes orders gets one to check it."""
        db = fleet_log.open_log()
        with db:
            # Two clicks at once, or a session closing the step, wait for each other here.
            db.execute("BEGIN IMMEDIATE")
            step = fleet_log.find_open_step(db, step_id)
            if step and edits_shown not in (None, len(step["edits"])):
                step = None
            if step:
                fleet_log.settle_step(db, step_id, "done")
                checking = [row for row in fleet_log.list_untold_steps(db) if row["step_id"] == step_id]
        db.close()
        if not step:
            self.send_body(409, "text/plain", b"not open, or edited since")
            return
        self.server.orders.add_notices(row["session_id"] for row in checking)
        self.send_json(200, {"checked_by": [row["ship"] for row in checking]})

    def save_clone_folder(self, folder):
        if not isinstance(folder, str):
            self.send_body(400, "text/plain", b"bad request")
            return
        db = fleet_log.open_log()
        with db:
            error = fleet_log.save_clone_folder(db, folder.strip())
        if not error:
            # Now rather than at the next check, or a start meanwhile would clone a repo the folder already holds.
            repos.refresh_clones(db)
        db.close()
        self.send_body(409 if error else 200, "text/plain", (error or "saved").encode())

    def check_key(self):
        return self.server.desk.check_key(self.headers.get("X-Bridge-Key"))

    def change_entries(self, change, *id_lists):
        if not all(isinstance(ids, list) and all(type(entry_id) is int and 0 < entry_id < 2 ** 63 for entry_id in ids) for ids in id_lists):
            self.send_body(400, "text/plain", b"bad request")
            return
        db = fleet_log.open_log()
        with db:
            change(db, *id_lists)
        db.close()
        self.send_body(200, "text/plain", b"ok")

    def read_json(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return None
        if not 0 <= length <= 16_000_000:
            return None
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            return None
        return body if isinstance(body, dict) else None

    def send_json(self, status, value):
        self.send_body(status, "application/json", json.dumps(value).encode())

    def send_body(self, status, content_type, body):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Security-Policy", CONTENT_POLICY)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def print_start_lines(*lines):
    # Whoever started the bridge may have stopped reading, so its output goes nowhere from here on rather than stop it.
    try:
        print(*lines, sep="\n", flush=True)
    except BrokenPipeError:
        pass
    os.dup2(os.open(os.devnull, os.O_WRONLY), 1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=1701)
    parser.add_argument("--lock-fd", type=int, help="the lock `agentfleet bridge` holds, which this bridge lets go once it listens")
    parser.add_argument("--check-seconds", type=float, default=SHIP_POLL_SECONDS, help="how long to wait between checks of the fleet; the tests shorten it")
    arguments = parser.parse_args()
    port = arguments.port
    # Hooks find no bridge until the first check is done, so none waits past its timeout for a notice it then loses.
    orders = OrderDesk()
    db = fleet_log.open_log()
    with db:
        fleet_log.fail_cut_off_clones(db)
    db.close()
    refresh_fleet(orders, new_pull_requests_only=False)
    server = BridgeServer(("127.0.0.1", port), BridgeHandler)
    server.desk, server.orders, server.briefings, server.start_id = AnswerDesk(), orders, BriefingDesk(), secrets.token_hex(8)
    server.repos = repos.RepoReader()
    threading.Thread(target=server.repos.read_forever, daemon=True).start()
    threading.Thread(target=poll_forever, args=(orders, arguments.check_seconds), daemon=True).start()
    threading.Thread(target=usage.read_usage_forever, daemon=True).start()
    threading.Thread(target=write_briefings_forever, args=(server.briefings,), daemon=True).start()
    link = f"http://127.0.0.1:{port}/#pair={server.desk.pairing_code}"
    print_start_lines(f"Bridge on http://127.0.0.1:{port}", f"Pairing your default browser; if no page opened, open this link: {link}")
    if arguments.lock_fd is not None:
        os.close(arguments.lock_fd)
    open_pairing_link(link)
    server.serve_forever()


if __name__ == "__main__":
    main()
