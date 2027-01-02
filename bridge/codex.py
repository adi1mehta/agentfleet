"""List the Codex sessions that are open, and read their conversations, which Codex keeps under `~/.codex`."""
import functools
import glob
import json
import os
import re
import subprocess
import time

import transcript

NEW_LOCK_SECONDS = 2
STEP_COMMAND = re.compile(r"\s*(?:\S*/)?agentfleet\s+steps?\b")
REQUEST_MARK = "agentfleet-request "
TURN_RECORDS = ("task_started", "task_complete", "turn_aborted")
TURN_LINE = re.compile(rb'"type":\s*"(?:turn_context|task_started|task_complete|turn_aborted)"')


def find_codex_home():
    return os.environ.get("CODEX_HOME") or os.path.expanduser("~/.codex")


def list_sessions():
    """The open sessions, each with the fields of its `ships` row, or None when Codex's locks can't be read."""
    holders = read_lock_holders()
    if holders is None:
        return None
    sessions, used_at, terminals = [], {}, {}
    for session_id, (pid, locked_at) in holders.items():
        path, running, folder = find_transcript(session_id), False, None
        opened = read_origin(path) if path else read_terminal(pid, locked_at)
        if not opened or not check_ship_source(opened["source"]):
            continue
        used_at[session_id] = locked_at
        if path:
            try:
                used_at[session_id] = max(locked_at, os.path.getmtime(path))
                running, folder = read_turn(path, since=locked_at)
            except OSError:
                return None
        session = {
            "session_id": session_id, "cwd": folder or opened["cwd"], "name": name_session(session_id), "session_kind": "interactive",
            "status": "working" if running else "idle", "parked": False, "finished": False,
        }
        if opened["source"] == "cli":
            terminals.setdefault(pid, []).append(session)
        else:
            sessions.append(session)
    # After /new and /resume a terminal keeps the lock of the session it left, until it closes.
    return sessions + [max(opened, key=lambda session: used_at[session["session_id"]]) for opened in terminals.values()]


def read_lock_holders():
    """The process that holds each session's lock and when it took it, or None when that can't be read; a crash leaves the file with no holder."""
    folder = os.path.join(find_codex_home(), "thread-writer-locks")
    try:
        paths = [os.path.join(folder, name) for name in os.listdir(folder) if re.fullmatch(r"[\w-]+\.lock", name)]
        if not paths:  # Without a path, lsof lists every open file on the machine.
            return {}
        listed = subprocess.run(["lsof", "-w", "-F", "pn", "--", *paths], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if listed.stderr and not listed.stdout:
        return None
    holders, pid = {}, None
    for line in listed.stdout.splitlines():
        if line.startswith("p"):
            pid = int(line[1:])
        elif line.startswith("n"):
            try:
                holders[os.path.basename(line).removesuffix(".lock")] = pid, os.path.getmtime(line[1:])
            except OSError:  # A session just closed, or the folder is gone; the next check tells which.
                return None
    return holders


def read_origin(path):
    """Where a session was started and from which folder, from its transcript's first line."""
    try:
        with open(path) as rollout:
            meta = json.loads(rollout.readline())["payload"]
        return {"source": meta["source"], "cwd": meta["cwd"]}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def read_terminal(pid, locked_at):
    """The same for a session with no transcript, which a terminal has until your first prompt and `codex exec` for a moment."""
    if time.time() - locked_at < NEW_LOCK_SECONDS:
        return None
    try:
        terminal = subprocess.run(["ps", "-o", "tty=", "-p", str(pid)], capture_output=True, text=True, timeout=10).stdout.strip()
        folder = subprocess.run(["lsof", "-a", "-p", str(pid), "-d", "cwd", "-F", "n"], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    cwd = re.search(r"^n(.+)", folder, re.M)
    return {"source": "cli", "cwd": cwd.group(1)} if cwd and terminal.strip("?-") else None


def check_ship_source(source):
    """Whether a session is a ship: not a scripted `codex exec` run, and not a subagent, whose source is an object."""
    return isinstance(source, str) and source != "exec"


def name_session(session_id):
    # Every id from the same minute starts with the same letters, so a session without a name goes by its last ones.
    name = f"codex-{session_id[-4:]}"
    try:
        with open(os.path.join(find_codex_home(), "session_index.jsonl")) as index:
            lines = [line for line in index if session_id in line]
        return json.loads(lines[-1])["thread_name"] or name
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return name


def find_transcript(session_id):
    if not re.fullmatch(r"[\w-]+", session_id):
        return None
    found = glob.glob(os.path.join(glob.escape(find_codex_home()), "sessions", "*", "*", "*", f"rollout-*-{session_id}.jsonl"))
    return max(found, default=None)


def read_event(event):
    """A hook event in the shape Claude Code sends, or None for one that says nothing about a ship."""
    name = event["hook_event_name"]
    origin = read_origin(find_transcript(event["session_id"]) or "")
    if not origin or not check_ship_source(origin["source"]):
        return None
    if event.get("agent_id") and name in ("Interrupt", "SubagentStop"):
        return {**event, "hook_event_name": "SubagentStop"}
    if event.get("agent_id") and name not in ("PreToolUse", "PermissionRequest", "PostToolUse"):
        return None
    if name == "Interrupt":
        return {**event, "hook_event_name": "Stop", "background_tasks": []}
    if name == "PermissionRequest" and event.get("tool_name") == "Bash":
        # Only this event has the reason Codex gives, and the call is matched to its `PostToolUse` by its input.
        return {**event, "tool_input": {key: value for key, value in (event.get("tool_input") or {}).items() if key != "description"}}
    return event


def write_step_request(arguments):
    """What a step command prints in Codex, whose sandbox keeps it from the fleet log; the hook files the step and answers."""
    return (f"{REQUEST_MARK}{json.dumps(arguments)}\nThis has not run yet: agentfleet's hook runs it now, and its answer comes beside this output. "
            "Without an answer, it did not run: give the step to the user in your reply.")


def read_step_requests(event):
    """The arguments of each step command a session ran. They are the session's words: nothing else in its output counts."""
    command, requests = (event.get("tool_input") or {}).get("command"), []
    if event["hook_event_name"] != "PostToolUse" or not isinstance(command, str) or not STEP_COMMAND.match(command):
        return []
    for line in str(event.get("tool_response")).splitlines():
        try:
            arguments = json.loads(line.removeprefix(REQUEST_MARK)) if line.startswith(REQUEST_MARK) else None
        except ValueError:
            continue
        if isinstance(arguments, list) and all(isinstance(word, str) for word in arguments) and arguments[:1] in (["step"], ["steps"]) and arguments not in requests:
            requests.append(arguments)
    return requests


def read_tail(path):
    end = os.path.getsize(path)
    return [record for _, record in transcript.read_records(path, max(0, end - transcript.TAIL_BYTES), end)]


def read_turn(path, since=0):
    """Whether the last turn goes on, and the folder it works in, from as far back as its start.

    An API error ends a turn without a hook, and a crash leaves one open from before the lock was taken."""
    size, span, turn, folder = os.path.getsize(path), transcript.TAIL_BYTES, None, None
    while True:
        start = max(0, size - span)
        with open(path, "rb") as rollout:
            rollout.seek(start)
            lines = [line for line in rollout.read(size - start).split(b"\n") if TURN_LINE.search(line)]
        for line in lines:
            try:
                record = json.loads(line)
                payload = record["payload"]
                if record["type"] == "turn_context":
                    folder = payload.get("cwd") or folder
                elif payload["type"] in TURN_RECORDS:
                    turn = record
            except (ValueError, KeyError, TypeError, AttributeError):
                continue
        if turn and folder or not start:
            break
        span *= 4
    # Codex cuts the time to whole milliseconds, and the lock file has the full one.
    running = turn and turn["payload"]["type"] == "task_started" and (transcript.read_moment(turn.get("timestamp")) or 0) + 0.001 > since
    return bool(running), folder


def check_turn_running(path):
    try:
        return read_turn(path)[0]
    except (OSError, TypeError):
        return False


def read_latest_text(path):
    try:
        messages = transcript.list_messages(enumerate(read_tail(path)), read_record)
    except (OSError, TypeError):
        return ""
    return next((message["text"] for message in reversed(messages) if message["kind"] in ("note", "reply")), "")


def read_record(record):
    """What one line of a conversation shows. Codex writes each message twice; the `event_msg` one leaves out what Codex adds to your prompts."""
    payload = record.get("payload")
    if record.get("type") == "response_item" and payload["type"].endswith("_call"):
        return [{"kind": "steps", "count": 1}]
    if record.get("type") != "event_msg":
        return []
    if payload["type"] == "task_complete" and payload.get("error"):
        return [{"kind": "event", "text": f"The turn ended on an error: {payload['error']['message']}"}]
    item = payload["item"] if payload["type"] == "item_completed" else payload
    text = item.get("message") or "\n".join(part["text"] for part in item.get("content") or [] if part["type"].lower() == "text")
    if not text.strip():
        return []
    if item["type"] in ("UserMessage", "user_message"):
        return [{"kind": "prompt", "text": text.strip(), "bridge": False}]
    if item["type"] in ("AgentMessage", "agent_message"):
        return [{"kind": "note" if item.get("phase") == "commentary" else "reply", "text": text.strip()}]
    return []


read_page = functools.partial(transcript.read_page, read_record=read_record)
list_directions = functools.partial(transcript.list_directions, read_record=read_record)
