#!/usr/bin/env python3
"""The bridge: a local page with every session as a ship around its repo, and what waits on you."""
import argparse
import hashlib
import hmac
import json
import os
import re
import secrets
import subprocess
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import fleet_log

PAGE = os.path.join(os.path.dirname(os.path.realpath(__file__)), "index.html")
SHIP_POLL_SECONDS = 5
PR_POLL_SECONDS = 60
WAIT_SECONDS = 5
RESOLVE_PATH = re.compile(r"^/api/entries/(\d+)/resolve$")
RESOLVE_ALL_PATH = re.compile(r"^/api/reports/resolve\?through=(\d+)$")
ANSWER_PATH = re.compile(r"^/api/answers/(\w+)$")


def read_running_sessions():
    try:
        result = subprocess.run(["claude", "agents", "--json"], capture_output=True, text=True, timeout=20)
        return json.loads(result.stdout) if result.returncode == 0 else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def refresh_ships(db):
    sessions = read_running_sessions()
    if sessions is None:
        return
    running = set()
    for session in sessions:
        running.add(session["sessionId"])
        fleet_log.save_ship(
            db, session["sessionId"], session.get("cwd"), name=session.get("name"), runtime="claude",
            status="working" if session.get("status") == "busy" else "idle", left_at=None,
        )
    for row in db.execute("SELECT session_id FROM ships WHERE runtime = 'claude' AND status != 'left'").fetchall():
        if row["session_id"] not in running:
            fleet_log.mark_ship_left(db, row["session_id"])


def read_pull_request_state(url):
    try:
        result = subprocess.run(["gh", "pr", "view", url, "--json", "state"], capture_output=True, text=True, timeout=20)
        return json.loads(result.stdout).get("state") if result.returncode == 0 else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def refresh_pull_requests(db):
    # Ask GitHub with no transaction open: hooks in every session wait on the write lock meanwhile.
    for row in db.execute("SELECT id, url FROM entries WHERE kind = 'pr' AND resolved_at IS NULL").fetchall():
        if read_pull_request_state(row["url"]) in ("MERGED", "CLOSED"):
            with db:
                fleet_log.resolve_entry(db, row["id"])


def refresh_fleet(include_pull_requests):
    db = fleet_log.open_log()
    with db:
        refresh_ships(db)
    if include_pull_requests:
        refresh_pull_requests(db)
    db.close()


def poll_forever():
    last_pr_check = time.time()
    while True:
        time.sleep(SHIP_POLL_SECONDS)
        due = time.time() - last_pr_check >= PR_POLL_SECONDS
        try:
            refresh_fleet(include_pull_requests=due)
        except Exception:
            traceback.print_exc()
        if due:
            last_pr_check = time.time()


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
        if self.path == "/":
            with open(PAGE, "rb") as page:
                self.send_body(200, "text/html; charset=utf-8", page.read())
        elif self.path == "/api/fleet":
            db = fleet_log.open_log()
            state = fleet_log.read_fleet(db)
            db.close()
            state["paired"] = self.server.desk.check_key(self.headers.get("X-Bridge-Key"))
            waits = self.server.desk.list_entry_waits() if state["paired"] else {}
            for hail in state["hails"]:
                wait = waits.get(hail["id"])
                if wait and wait["request_key"] == hail["request_key"] and wait["session_id"] == hail["session_id"]:
                    hail["request"] = {key: wait[key] for key in ("key", "tool_name", "tool_input")}
            self.send_json(200, state)
        else:
            self.send_body(404, "text/plain", b"not found")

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
        elif not self.server.desk.check_key(self.headers.get("X-Bridge-Key")):
            self.send_body(403, "text/plain", b"open the link the bridge printed when it started")
        elif ANSWER_PATH.match(self.path):
            status = self.server.desk.save_answer(ANSWER_PATH.match(self.path).group(1), body)
            self.send_body(status, "text/plain", b"ok" if status == 200 else b"not answerable")
        elif RESOLVE_PATH.match(self.path) or RESOLVE_ALL_PATH.match(self.path):
            self.resolve_requested_entries()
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

    def resolve_requested_entries(self):
        match, match_all = RESOLVE_PATH.match(self.path), RESOLVE_ALL_PATH.match(self.path)
        db = fleet_log.open_log()
        with db:
            if match_all:
                fleet_log.resolve_reports(db, int(match_all.group(1)))
                found = True
            else:
                found = fleet_log.resolve_entry(db, int(match.group(1)))
        db.close()
        self.send_body(200 if found else 404, "text/plain", b"ok" if found else b"not found")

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
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=1701)
    port = parser.parse_args().port
    refresh_fleet(include_pull_requests=True)
    threading.Thread(target=poll_forever, daemon=True).start()
    server = ThreadingHTTPServer(("127.0.0.1", port), BridgeHandler)
    server.desk = AnswerDesk()
    print(f"Bridge on http://127.0.0.1:{port}", flush=True)
    print(f"To answer from the page, open this link once: http://127.0.0.1:{port}/#pair={server.desk.pairing_code}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
