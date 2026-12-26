"""What the hooks that wait for you on the bridge share."""
import http.client
import json
import os
import subprocess
import urllib.error
import urllib.request


# Past any proxy in the environment: it would get the orders' place and could answer for you.
BRIDGE = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def check_terminal_session():
    # Nobody sits at a scripted `claude -p` run, and it doesn't exit before its hooks do.
    return os.environ.get("CLAUDE_CODE_ENTRYPOINT") == "cli"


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


def watch_session():
    """Return a check for whether the session that runs this hook is still there."""
    shell = os.getppid()
    session = read_parent_pid(shell)  # Claude Code runs the hook through sh.
    return lambda: os.getppid() == shell and check_process(session)


def call_bridge(path, body, timeout=10):
    """Post to the bridge and return its reply, empty when it gives none; raise ConnectionRefusedError when no bridge runs."""
    request = urllib.request.Request(
        f"http://127.0.0.1:{os.environ.get('AGENTFLEET_BRIDGE_PORT', '1701')}{path}", data=json.dumps(body).encode(), method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        # Longer than the bridge waits for the fleet log, so what it hands over still finds this hook.
        with BRIDGE.open(request, timeout=timeout) as response:
            return json.load(response)
    except urllib.error.URLError as error:
        if isinstance(error.reason, ConnectionRefusedError):
            raise error.reason
        return {}
    except (OSError, ValueError, http.client.HTTPException):
        return {}
