#!/usr/bin/env python3
"""Wait for your answer to a picker or permission prompt on the bridge, and hand it to Claude Code.

Prints nothing, so the prompt stays in the terminal, unless you answered on the bridge. It stops waiting once
the prompt is answered in the terminal, dismissed on the bridge or never reached the fleet log, or when its
session ends. While no bridge runs it keeps trying, except in a scripted run, which would hang.
"""
import json
import os
import secrets
import sys
import time

# Hooks run through links in ~/.claude/hooks, so find the repo from the link's target.
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "bridge"))
import fleet_log  # noqa: E402
import waiting  # noqa: E402

POLL_SECONDS = 0.5
UNRECORDED_SECONDS = 10


def find_open_entry(db, request_key):
    row = db.execute(
        "SELECT id FROM entries WHERE request_key = ? AND resolved_at IS NULL ORDER BY id DESC LIMIT 1", (request_key,)
    ).fetchone()
    return row["id"] if row else None


def build_decision(event, answer):
    if answer.get("behavior") == "deny":
        return {"behavior": "deny", "message": "The user denied this on the bridge."}
    if event["tool_name"] == "AskUserQuestion":
        return {"behavior": "allow", "updatedInput": {**event["tool_input"], "answers": answer["answers"]}}
    return {"behavior": "allow"}


def wait_for_answer(event):
    request_key = fleet_log.make_request_key(event["session_id"], event["tool_name"], event["tool_input"])
    started, entry_id, check_session = time.time(), None, waiting.watch_session()
    request = {**{key: event[key] for key in ("session_id", "tool_name", "tool_input")}, "nonce": secrets.token_hex(16)}
    db = fleet_log.open_log()
    try:
        while check_session():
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
                answer = waiting.call_bridge("/api/waits", {**request, "entry_id": entry_id}).get("answer")
            except ConnectionRefusedError:
                if not waiting.check_terminal_session():
                    return
                continue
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
        fleet_log.log_error()


if __name__ == "__main__":
    main()
