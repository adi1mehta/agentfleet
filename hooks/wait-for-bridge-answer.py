#!/usr/bin/env python3
"""Wait for your answer to a picker or permission prompt on the bridge, and hand it to Claude Code.

Prints nothing, so the prompt stays in the terminal, unless you answered on the bridge. It stops waiting once
the prompt is answered in the terminal, dismissed on the bridge or never reached the fleet log, when no bridge
runs, or when its session ends.
"""
import json
import os
import secrets
import subprocess
import sys
import time
import traceback
import urllib.error
import urllib.request

# Hooks run through links in ~/.claude/hooks, so find the repo from the link's target.
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "bridge"))
import fleet_log  # noqa: E402

POLL_SECONDS = 0.5
UNRECORDED_SECONDS = 10


def read_parent_pid(pid):
    result = subprocess.run(["ps", "-o", "ppid=", "-p", str(pid)], capture_output=True, text=True)
    return int(result.stdout.strip() or 0)


def check_process(pid):
    if pid <= 1:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    return True


def find_open_entry(db, request_key):
    row = db.execute(
        "SELECT id FROM entries WHERE request_key = ? AND resolved_at IS NULL ORDER BY id DESC LIMIT 1", (request_key,)
    ).fetchone()
    return row["id"] if row else None


def fetch_answer(event, entry_id, nonce):
    """Ask the bridge for an answer; raise ConnectionRefusedError when no bridge runs."""
    port = os.environ.get("AGENTFLEET_BRIDGE_PORT", "1701")
    request = {key: event[key] for key in ("session_id", "tool_name", "tool_input")}
    body = json.dumps({**request, "entry_id": entry_id, "nonce": nonce}).encode()
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/api/waits", data=body, method="POST", headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(request, timeout=2) as response:
            return json.load(response).get("answer")
    except urllib.error.URLError as error:
        if isinstance(error.reason, ConnectionRefusedError):
            raise error.reason
        return None
    except (OSError, ValueError):
        return None


def build_decision(event, answer):
    if answer.get("behavior") == "deny":
        return {"behavior": "deny", "message": "The user denied this on the bridge."}
    if event["tool_name"] == "AskUserQuestion":
        return {"behavior": "allow", "updatedInput": {**event["tool_input"], "answers": answer["answers"]}}
    return {"behavior": "allow"}


def wait_for_answer(event):
    request_key = fleet_log.make_request_key(event["session_id"], event["tool_name"], event["tool_input"])
    started, shell, entry_id, nonce = time.time(), os.getppid(), None, secrets.token_hex(16)
    session = read_parent_pid(shell)  # Claude Code runs the hook through sh.
    db = fleet_log.open_log()
    try:
        while os.getppid() == shell and check_process(session):
            # Sleep first: fleet-log.py records this same request alongside this hook.
            time.sleep(POLL_SECONDS)
            entry_id = entry_id or find_open_entry(db, request_key)
            if entry_id is None:
                if time.time() - started > UNRECORDED_SECONDS:
                    return
                continue
            if not fleet_log.check_entry_open(db, entry_id):
                return
            try:
                answer = fetch_answer(event, entry_id, nonce)
            except ConnectionRefusedError:
                return
            if answer:
                print(json.dumps({"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": build_decision(event, answer)}}), flush=True)
                with db:
                    fleet_log.clear_messages(db, [entry_id])
                return
    finally:
        db.close()
    return


def main():
    try:
        event = json.load(sys.stdin)
        event["session_id"], event["tool_name"], event["tool_input"]
    except (ValueError, KeyError, TypeError):
        return
    try:
        wait_for_answer(event)
    except Exception:
        try:
            with open(os.path.join(fleet_log.find_fleet_home(), "fleet-log-errors.log"), "a") as log:
                log.write(traceback.format_exc())
        except OSError:
            pass


if __name__ == "__main__":
    main()
