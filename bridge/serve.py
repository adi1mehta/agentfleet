#!/usr/bin/env python3
"""The bridge: a local page with every session as a ship around its repo, and what waits on you."""
import argparse
import json
import os
import re
import subprocess
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import fleet_log

PAGE = os.path.join(os.path.dirname(os.path.realpath(__file__)), "index.html")
SHIP_POLL_SECONDS = 5
PR_POLL_SECONDS = 60
RESOLVE_PATH = re.compile(r"^/api/entries/(\d+)/resolve$")
RESOLVE_ALL_PATH = re.compile(r"^/api/reports/resolve\?through=(\d+)$")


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
                fleet_log.resolve_entry(db, row["id"], "pr")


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
            self.send_body(200, "application/json", json.dumps(state).encode())
        else:
            self.send_body(404, "text/plain", b"not found")

    def do_POST(self):
        if not self.verify_local_origin():
            return
        match, match_all = RESOLVE_PATH.match(self.path), RESOLVE_ALL_PATH.match(self.path)
        if not (match or match_all):
            self.send_body(404, "text/plain", b"not found")
            return
        db = fleet_log.open_log()
        with db:
            if match_all:
                fleet_log.resolve_reports(db, int(match_all.group(1)))
                found = True
            else:
                found = fleet_log.resolve_entry(db, int(match.group(1)), "report")
        db.close()
        self.send_body(200 if found else 404, "text/plain", b"ok" if found else b"not found")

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
    print(f"Bridge on http://127.0.0.1:{port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
