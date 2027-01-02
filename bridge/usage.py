"""How much of each agent's plan is used and when it resets, asked of the agent's own program, which signs in by itself."""
import json
import os
import signal
import subprocess
import threading
import time
import traceback
from contextlib import suppress
from datetime import datetime

import briefings
import fleet_log

READ_SECONDS = 300
ANSWER_SECONDS = 60
SESSION_MINUTES, WEEK_MINUTES = 300, 10080
SIGNED_OUT = "signed out"
NOT_FOUND = "missing"
NO_ANSWER = "no answer"


class UsageError(Exception):
    """Why there is no usage: SIGNED_OUT, NOT_FOUND or NO_ANSWER."""


def build_window(minutes, used_percent, resets_at, model=None):
    return {"minutes": int(minutes), "used_percent": int(used_percent), "resets_at": resets_at, "model": model}


def run_claude(*args):
    # In the briefings' folder, whose sessions the bridge never lists as ships.
    home = briefings.find_briefing_home()
    os.makedirs(home, exist_ok=True)
    return subprocess.run(["claude", *args], cwd=home, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=ANSWER_SECONDS)


def read_claude_usage():
    """The limits in the `usage_report` of `/usage`, which calls no model; its documentation says the shape may change."""
    printed = run_claude("-p", "/usage", "--tools", "", "--safe-mode", "--no-session-persistence", "--output-format", "stream-json", "--verbose").stdout
    report = next((message["usage_report"] for message in map(json.loads, printed.splitlines()) if message.get("usage_report")), None)
    if report is None:
        raise UsageError(NO_ANSWER if json.loads(run_claude("auth", "status", "--json").stdout)["loggedIn"] else SIGNED_OUT)
    windows = []
    for limit in report["rate_limits"]["limits"]:
        resets_at = datetime.fromisoformat(limit["resets_at"]).timestamp() if limit.get("resets_at") else None
        if limit["kind"] in ("session", "weekly_all"):
            windows.append(build_window(SESSION_MINUTES if limit["kind"] == "session" else WEEK_MINUTES, limit["percent"], resets_at))
        elif limit["kind"] == "weekly_scoped" and (limit.get("scope") or {}).get("model"):
            windows.append(build_window(WEEK_MINUTES, limit["percent"], resets_at, limit["scope"]["model"]["display_name"]))
    return windows


def ask_codex(server, number, method, params=None):
    server.stdin.write(json.dumps({"id": number, "method": method, "params": params}) + "\n")
    server.stdin.flush()
    return next(answer for answer in map(json.loads, server.stdout) if answer.get("id") == number)


def read_codex_usage():
    # Its own process group, since `codex` can be a script that runs the real program. It ends once its input closes.
    with subprocess.Popen(
        ["codex", "app-server"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, start_new_session=True,
    ) as server:
        timer = threading.Timer(ANSWER_SECONDS, os.killpg, (server.pid, signal.SIGKILL))
        timer.start()
        try:
            ask_codex(server, 1, "initialize", {"clientInfo": {"name": "agentfleet", "version": "1"}})
            server.stdin.write('{"method": "initialized"}\n')
            answer = ask_codex(server, 2, "account/rateLimits/read")
        finally:
            with suppress(OSError):
                server.stdin.close()
            # Still under the timer, for a program that doesn't end.
            server.wait()
            timer.cancel()
    if "error" in answer:
        raise UsageError(SIGNED_OUT if "codex account authentication required" in answer["error"]["message"] else NO_ANSWER)
    limits = answer["result"]["rateLimits"]
    return [
        build_window(limit["windowDurationMins"], limit["usedPercent"], limit.get("resetsAt"))
        for limit in (limits["primary"], limits["secondary"]) if limit and limit.get("windowDurationMins")
    ]


READERS = {"Claude": read_claude_usage, "Codex": read_codex_usage}


def read_usage(agent):
    """The agent's limits, or None and why there are none."""
    try:
        windows = READERS[agent]()
        return (windows, None) if any(window["model"] is None for window in windows) else (None, NO_ANSWER)
    except UsageError as error:
        return None, str(error)
    except FileNotFoundError:
        return None, NOT_FOUND
    except (OSError, ValueError, KeyError, TypeError, AttributeError, StopIteration, subprocess.TimeoutExpired):
        return None, NO_ANSWER


def read_usage_forever():
    while True:
        for agent in READERS:
            try:
                windows, problem = read_usage(agent)
                db = fleet_log.open_log()
                with db:
                    fleet_log.save_agent_usage(db, agent, windows, problem)
                db.close()
            except Exception:
                traceback.print_exc()
        time.sleep(READ_SECONDS)


def list_agents(db):
    """Every agent for the page; one not read yet has no `tried_at`, and one that has answered before has its `read_at`."""
    saved = fleet_log.list_agent_usage(db)
    unread = {"windows": None, "problem": None, "read_at": None, "tried_at": None}
    return [{"name": agent, **saved.get(agent, unread)} for agent in READERS]
