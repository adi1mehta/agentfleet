"""List, start, stop and resume Claude Code sessions, and find where Claude Code keeps their conversations."""
import glob
import json
import os
import re
import subprocess

import transcript

STARTED_SESSION = re.compile(r"^backgrounded · (\w+)", re.MULTILINE)


def read_session_list(*flags):
    try:
        result = subprocess.run(["claude", "agents", "--json", *flags], capture_output=True, text=True, timeout=20)
        return json.loads(result.stdout) if result.returncode == 0 else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def list_sessions():
    """Every session Claude Code still knows, each with the fields of its `ships` row and whether it `finished`, or None when the list can't be read."""
    sessions = read_session_list("--all")
    # A running session comes before a finished one with its id: you can resume a background session in a terminal.
    return None if sessions is None else sorted((
        {
            "session_id": session["sessionId"], "cwd": session.get("cwd"), "name": session.get("name"), "session_kind": session.get("kind"),
            # A session waiting on a prompt is still in its turn.
            "status": "working" if session.get("status") in ("busy", "waiting") else "idle",
            # Claude Code stops the process of a background session that sits idle for an hour.
            "parked": session.get("kind") == "background" and not session.get("pid"),
            # One that wasn't waiting for an answer counts as done from then on, as one you or the bridge stopped does.
            "finished": session.get("kind") == "background" and not session.get("pid") and session.get("state") != "blocked",
        }
        for session in sessions
    ), key=lambda session: session["finished"])


def launch_session(command, folder):
    """Run `claude --bg` in the folder; return what it printed, and why it failed or None."""
    try:
        result = subprocess.run(command, cwd=folder, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
        error = None if result.returncode == 0 else (result.stderr or result.stdout).strip() or f"claude exited with {result.returncode}"
    except (OSError, subprocess.TimeoutExpired) as failure:
        return "", str(failure)[-2000:]
    return result.stdout, error and error[-2000:]


def start_session(name, folder, prompt):
    """Start a session in the background; return the short id its session id starts with, and why it didn't start or None."""
    printed, error = launch_session(["claude", "--bg", "--name", name, "--", prompt], folder)
    if error:
        return None, error
    # The session runs with the variables of a process Claude Code already had, not the bridge's, so only the id printed here tells it apart.
    started = STARTED_SESSION.search(printed)
    return (started.group(1), None) if started else (None, f"claude --bg didn't print the session it started: {printed.strip()[-1000:]}")


def stop_session(session_id):
    try:
        if subprocess.run(["claude", "stop", session_id], stdin=subprocess.DEVNULL, capture_output=True, timeout=30).returncode == 0:
            return True
    except (OSError, subprocess.TimeoutExpired):
        return False
    return next((session["finished"] for session in list_sessions() or [] if session["session_id"] == session_id), False)


def resume_session(session_id, name, prompt):
    """Start a session that ended again in the background, under `name` if Claude Code has none for it; return why it can't, or None."""
    path = find_transcript(session_id)
    folder, error = find_session_folder(session_id)
    if error:
        return error
    background = read_session_list("--all")
    if background is None:
        return "The bridge can't read Claude Code's list of sessions. Try again."
    # Claude Code keeps the name of a session that ran in the background, and any flag would start a copy of it; one from a terminal gets a new name unless it's passed its own.
    kept = any(session.get("sessionId") == session_id for session in background)
    name = None if kept else transcript.read_given_name(path) or name
    return launch_session(["claude", "--bg", *(["--name", name] if name else []), "--resume", session_id, "--", prompt], folder)[1]


def start_parked_session(session_id, folder, prompt):
    """Start a session whose process Claude Code stopped, from the folder `find_session_folder` gives; return why it can't, or None."""
    # Any flag would start a copy.
    return launch_session(["claude", "--bg", "--resume", session_id, "--", prompt], folder)[1]


def find_transcript(session_id):
    if not re.fullmatch(r"[\w-]+", session_id):
        return None
    home = os.environ.get("CLAUDE_HOME") or os.path.expanduser("~/.claude")
    found = glob.glob(os.path.join(glob.escape(home), "projects", "*", f"{session_id}.jsonl"))
    return max(found, key=os.path.getmtime, default=None)


def read_page(path, **cursor):
    return transcript.read_page(path, **cursor)


def list_directions(path, since, limit):
    return transcript.list_directions(path, since, limit)


def read_latest_text(path):
    return transcript.read_latest_text(path)


def check_turn_running(path):
    return transcript.check_turn_running(path)


def find_session_folder(session_id):
    """The folder Claude Code keeps the session's conversation under, and why the session can't start there or None."""
    path = find_transcript(session_id)
    folder = path and read_project_folder(path)
    if not (folder and os.path.isdir(folder)):
        return None, "The folder it ran in is gone, so Claude Code can't find its conversation."
    return folder, None


def read_project_folder(path):
    # Claude Code files a conversation under its folder's path with every character but letters and digits as a dash, and can move it when the session enters a worktree.
    project = os.path.basename(os.path.dirname(path))
    try:
        size = os.path.getsize(path)
        records = [
            *transcript.read_records(path, 0, min(size, transcript.TAIL_BYTES)),
            *transcript.read_records(path, max(0, size - transcript.TAIL_BYTES), size),
        ]
    except OSError:
        return None
    return next((record["cwd"] for _, record in records if isinstance(record.get("cwd"), str) and re.sub(r"[^A-Za-z0-9]", "-", record["cwd"]) == project), None)
