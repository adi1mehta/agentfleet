#!/usr/bin/env python3
"""Wait for an order you send a ship from the bridge, a check of a step you did, or a notice the bridge sends, and wake its session with it.

Claude Code runs this in the background from the start of a session and from each prompt. When it exits with
code 2, Claude Code starts a turn with what it printed to stderr. It stops when a later one takes over or the
session ends, and never waits in a scripted run.
"""
import json
import os
import secrets
import sys
import time

# Hooks run through links in ~/.claude/hooks, so find the repo from the link's target.
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "bridge"))
import fleet_log  # noqa: E402
import transcript  # noqa: E402
import waiting  # noqa: E402

POLL_SECONDS = 1


def wait_for_order(session_id, cwd):
    hook_id, check_session = secrets.token_hex(8), waiting.watch_session()
    db = fleet_log.open_log()
    try:
        with db:
            fleet_log.save_ship(db, session_id, cwd, orders_hook=hook_id)
        while check_session() and fleet_log.check_orders_hook(db, session_id, hook_id):
            try:
                reply = waiting.call_bridge("/api/orders/next", {"session_id": session_id})
            except ConnectionRefusedError:
                reply = {}
            if reply.get("order"):
                return reply
            time.sleep(POLL_SECONDS)
    finally:
        db.close()
    return None


def main():
    if not waiting.check_terminal_session():
        return
    try:
        event = json.load(sys.stdin)
        reply = wait_for_order(event["session_id"], event.get("cwd"))
    except (ValueError, KeyError, TypeError):
        return
    except Exception:
        fleet_log.log_error()
        return
    if reply:
        notices = {
            "pull_request": transcript.NOTICE_INTRODUCTION, "step": transcript.STEP_NOTICE_INTRODUCTION, "workers": transcript.WORKER_NEWS_INTRODUCTION,
            "tell": transcript.TELL_INTRODUCTION,
        }
        introduction = notices.get(reply.get("notice"), transcript.ORDER_INTRODUCTION)
        print(f"{introduction}\n\n{reply['order']}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
