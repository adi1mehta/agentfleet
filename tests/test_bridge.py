import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from contextlib import contextmanager
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
HOOK = REPO / "hooks" / "fleet-log.py"
SERVER = REPO / "bridge" / "serve.py"

FAKE_CLAUDE = """#!/bin/sh
cat "$FAKE_AGENTS_FILE"
"""
FAKE_GH = """#!/bin/sh
cat "$FAKE_PR_STATE_FILE"
"""


@pytest.fixture
def fleet(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, body in (("claude", FAKE_CLAUDE), ("gh", FAKE_GH)):
        path = bin_dir / name
        path.write_text(body)
        path.chmod(0o755)
    agents_file = tmp_path / "agents.json"
    agents_file.write_text("[]")
    pr_file = tmp_path / "pr.json"
    pr_file.write_text('{"state": "OPEN"}')
    env = {
        **os.environ,
        "AGENTFLEET_HOME": str(tmp_path / "home"),
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "FAKE_AGENTS_FILE": str(agents_file),
        "FAKE_PR_STATE_FILE": str(pr_file),
    }
    return Fleet(env, agents_file, pr_file)


class Fleet:
    def __init__(self, env, agents_file, pr_file):
        self.env, self.agents_file, self.pr_file = env, agents_file, pr_file

    def set_running_sessions(self, *sessions):
        self.agents_file.write_text(json.dumps([
            {"sessionId": sid, "name": name, "cwd": cwd, "status": status, "kind": "interactive", "pid": 1, "startedAt": 0}
            for sid, name, cwd, status in sessions
        ]))

    def send_hook(self, payload):
        result = subprocess.run(
            [sys.executable, str(HOOK)], input=json.dumps(payload) if isinstance(payload, dict) else payload,
            capture_output=True, text=True, env=self.env, timeout=10,
        )
        assert result.returncode == 0, result.stderr
        assert result.stdout == "", "the hook must print nothing: stdout becomes session context"
        return result

    @contextmanager
    def start_bridge(self):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        process = subprocess.Popen(
            [sys.executable, str(SERVER), "--port", str(port)], env=self.env,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        base = f"http://127.0.0.1:{port}"
        try:
            for _ in range(50):
                try:
                    urllib.request.urlopen(base + "/api/fleet", timeout=1)
                    break
                except OSError:
                    time.sleep(0.1)
            yield Bridge(base)
        finally:
            process.terminate()
            process.wait(timeout=5)


class Bridge:
    def __init__(self, base):
        self.base = base

    def read_fleet(self):
        with urllib.request.urlopen(self.base + "/api/fleet", timeout=5) as response:
            return json.load(response)

    def mark_read(self, entry_id):
        request = urllib.request.Request(f"{self.base}/api/entries/{entry_id}/resolve", method="POST")
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status

    def read_page(self):
        with urllib.request.urlopen(self.base + "/", timeout=5) as response:
            return response.read().decode()


def find_ship(fleet_state, name):
    return next(ship for ship in fleet_state["ships"] if ship["name"] == name)


def build_event(event, session="s1", cwd="/work/projects/api", **fields):
    return {"hook_event_name": event, "session_id": session, "cwd": cwd, "transcript_path": "/dev/null", **fields}


def test_running_sessions_appear_as_ships_around_their_repo(fleet):
    fleet.set_running_sessions(
        ("s1", "checkout", "/work/projects/api/.claude/worktrees/feat-checkout", "busy"),
        ("s2", "search", "/work/projects/web/main", "idle"),
    )
    with fleet.start_bridge() as bridge:
        state = bridge.read_fleet()
        assert "agentfleet" in bridge.read_page()
    assert {planet["repo"] for planet in state["planets"]} == {"api", "web"}
    assert find_ship(state, "checkout")["state"] == "working"
    assert find_ship(state, "search")["state"] == "idle"
    assert state["counts"]["idle"] == 1


def test_prompt_sets_the_mission_and_a_final_answer_waits_as_a_report(fleet):
    fleet.set_running_sessions(("s1", "checkout", "/work/projects/api", "idle"))
    fleet.send_hook(build_event("SessionStart", source="startup"))
    fleet.send_hook(build_event("UserPromptSubmit", prompt="Add refunds to checkout\nwith partial amounts"))
    fleet.send_hook(build_event("Stop", last_assistant_message="Refunds are in, and the tests pass.", stop_hook_active=False))
    with fleet.start_bridge() as bridge:
        state = bridge.read_fleet()
        ship = find_ship(state, "checkout")
        assert ship["mission"] == "Add refunds to checkout"
        assert ship["state"] == "report"
        [report] = state["reports"]
        assert report["text"] == "Refunds are in, and the tests pass."
        assert bridge.mark_read(report["id"]) == 200
        state = bridge.read_fleet()
    assert state["reports"] == []
    assert find_ship(state, "checkout")["state"] == "idle"


def test_a_turn_ending_in_a_question_is_a_hail_until_you_reply(fleet):
    fleet.set_running_sessions(("s1", "checkout", "/work/projects/api", "idle"))
    fleet.send_hook(build_event("Stop", last_assistant_message="The migration is ready.\n\nShould I run it on staging now?"))
    with fleet.start_bridge() as bridge:
        state = bridge.read_fleet()
    assert find_ship(state, "checkout")["state"] == "asks"
    [hail] = state["hails"]
    assert hail["kind"] == "question"
    assert "Should I run it on staging now?" in hail["text"]

    fleet.send_hook(build_event("UserPromptSubmit", prompt="yes"))
    with fleet.start_bridge() as bridge:
        state = bridge.read_fleet()
    assert state["hails"] == []


def test_a_picker_question_is_a_hail_with_its_options_until_answered(fleet):
    fleet.set_running_sessions(("s1", "checkout", "/work/projects/api", "busy"))
    questions = [{"question": "Which payment provider?", "header": "Provider", "multiSelect": False,
                  "options": [{"label": "Stripe", "description": "a"}, {"label": "Adyen", "description": "b"}]}]
    fleet.send_hook(build_event("PreToolUse", tool_name="AskUserQuestion", tool_input={"questions": questions}))
    with fleet.start_bridge() as bridge:
        state = bridge.read_fleet()
    assert find_ship(state, "checkout")["state"] == "asks"
    [hail] = state["hails"]
    assert hail["kind"] == "picker"
    assert hail["options"] == [{"question": "Which payment provider?", "options": ["Stripe", "Adyen"]}]

    fleet.send_hook(build_event("PostToolUse", tool_name="AskUserQuestion", tool_input={"questions": questions}, tool_response={}))
    with fleet.start_bridge() as bridge:
        assert bridge.read_fleet()["hails"] == []


def test_a_permission_prompt_is_a_hail_until_the_next_tool_runs(fleet):
    fleet.set_running_sessions(("s1", "checkout", "/work/projects/api", "busy"))
    fleet.send_hook(build_event("Notification", notification_type="permission_prompt", message="Claude needs your permission to use Bash"))
    with fleet.start_bridge() as bridge:
        [hail] = bridge.read_fleet()["hails"]
    assert hail["kind"] == "permission"

    fleet.send_hook(build_event("PostToolUse", tool_name="Bash", tool_input={"command": "ls"}, tool_response={"stdout": ""}))
    with fleet.start_bridge() as bridge:
        assert bridge.read_fleet()["hails"] == []


def test_a_pull_request_waits_on_you_until_github_says_merged(fleet):
    fleet.set_running_sessions(("s1", "checkout", "/work/projects/api", "idle"))
    fleet.send_hook(build_event(
        "PostToolUse", tool_name="Bash",
        tool_input={"command": "gh pr create --draft --title 'Add refunds'"},
        tool_response={"stdout": "https://github.com/acme/api/pull/42\n", "stderr": ""},
    ))
    with fleet.start_bridge() as bridge:
        state = bridge.read_fleet()
    [hail] = state["hails"]
    assert hail["kind"] == "pr"
    assert hail["url"] == "https://github.com/acme/api/pull/42"
    assert find_ship(state, "checkout")["state"] == "asks"

    fleet.pr_file.write_text('{"state": "MERGED"}')
    with fleet.start_bridge() as bridge:
        assert bridge.read_fleet()["hails"] == []


def test_a_session_that_exits_leaves_orbit(fleet):
    fleet.set_running_sessions(("s1", "checkout", "/work/projects/api", "idle"))
    fleet.send_hook(build_event("SessionStart", source="startup"))
    fleet.send_hook(build_event("SessionEnd", reason="prompt_input_exit"))
    fleet.set_running_sessions()
    with fleet.start_bridge() as bridge:
        assert bridge.read_fleet()["ships"] == []


def test_the_hook_never_fails_a_session(fleet):
    fleet.send_hook("not json")
    fleet.send_hook({"hook_event_name": "Stop"})
