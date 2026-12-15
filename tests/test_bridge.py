import http.client
import json
import os
import queue
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from contextlib import contextmanager, suppress
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
HOOK = REPO / "hooks" / "fleet-log.py"
ANSWER_HOOK = REPO / "hooks" / "wait-for-bridge-answer.py"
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
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    env = {
        **os.environ,
        "AGENTFLEET_HOME": str(tmp_path / "home"),
        "CLAUDE_HOME": str(tmp_path / "claude"),
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "FAKE_AGENTS_FILE": str(agents_file),
        "FAKE_PR_STATE_FILE": str(pr_file),
        "AGENTFLEET_BRIDGE_PORT": str(port),
    }
    fleet = Fleet(env, agents_file, pr_file, bin_dir, tmp_path)
    yield fleet
    for process in fleet.answer_hooks:
        if process.poll() is None:
            process.kill()


class Fleet:
    def __init__(self, env, agents_file, pr_file, bin_dir, tmp_path):
        self.env, self.agents_file, self.pr_file = env, agents_file, pr_file
        self.bin_dir, self.tmp_path = bin_dir, tmp_path
        self.answer_hooks = []

    def set_running_sessions(self, *sessions):
        self.agents_file.write_text(json.dumps([
            {"sessionId": sid, "name": name, "cwd": cwd, "status": status, "kind": "interactive", "pid": 1, "startedAt": 0}
            for sid, name, cwd, status in sessions
        ]))

    def write_transcript(self, *records, session="s1"):
        folder = Path(self.env["CLAUDE_HOME"]) / "projects" / "-work-projects-api"
        folder.mkdir(parents=True, exist_ok=True)
        with open(folder / f"{session}.jsonl", "a") as transcript:
            transcript.write("".join(record if isinstance(record, str) else json.dumps(record) + "\n" for record in records))

    def break_session_list(self):
        self.agents_file.write_text("not json")

    def send_hook(self, payload):
        result = subprocess.run(
            [sys.executable, str(HOOK)], input=json.dumps(payload) if isinstance(payload, dict) else payload,
            capture_output=True, text=True, env=self.env, timeout=10,
        )
        assert result.returncode == 0, result.stderr
        assert result.stdout == "", "the hook must print nothing: stdout becomes session context"
        return result

    def start_answer_hook(self, event):
        process = subprocess.Popen(
            [sys.executable, str(ANSWER_HOOK)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, env=self.env,
        )
        process.stdin.write(json.dumps(event))
        process.stdin.close()
        self.answer_hooks.append(process)
        return process

    def read_decision(self, process):
        process.wait(timeout=10)
        output, errors = process.stdout.read(), process.stderr.read()
        assert process.returncode == 0, errors
        if not output:
            return None
        decision = json.loads(output)["hookSpecificOutput"]
        assert decision["hookEventName"] == "PermissionRequest"
        return decision["decision"]

    @contextmanager
    def start_bridge(self, paired=True):
        port = self.env["AGENTFLEET_BRIDGE_PORT"]
        process = subprocess.Popen(
            [sys.executable, str(SERVER), "--port", port], env=self.env,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        try:
            lines = queue.Queue()
            threading.Thread(target=lambda: [lines.put(line) for line in process.stdout], daemon=True).start()
            printed = ""
            while "#pair=" not in printed:
                printed += lines.get(timeout=10)
            bridge = Bridge(f"http://127.0.0.1:{port}", printed.split("#pair=")[1].split()[0])
            if paired:
                assert bridge.pair(bridge.pairing_code) == 200
            yield bridge
        finally:
            process.terminate()
            process.wait(timeout=5)


class Bridge:
    def __init__(self, base, pairing_code):
        self.base, self.pairing_code, self.key = base, pairing_code, None

    def send_request(self, path, method="GET", headers=None, body=None):
        headers = {**({"X-Bridge-Key": self.key} if self.key else {}), **(headers or {})}
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                self.last_body = response.read()
                return response.status
        except urllib.error.HTTPError as error:
            return error.code

    def read_fleet(self):
        assert self.send_request("/api/fleet") == 200
        return json.loads(self.last_body)

    def pair(self, code):
        status = self.send_request("/api/pair", "POST", body={"code": code})
        if status == 200:
            self.key = json.loads(self.last_body)["key"]
        return status

    def read_report(self, session, report_id):
        return self.send_request(f"/api/ships/{session}/read?through={report_id}", "POST", {"Origin": self.base})

    def read_channel(self, session="s1", query=""):
        assert self.send_request(f"/api/ships/{session}/messages{query}") == 200
        return json.loads(self.last_body)

    def answer(self, request_key, answer):
        return self.send_request(f"/api/answers/{request_key}", "POST", body=answer)

    def wait_for_answerable_hail(self):
        for _ in range(50):
            hail = next((hail for hail in list_hails(self.read_fleet()) if hail.get("request")), None)
            if hail:
                return hail
            time.sleep(0.1)
        raise AssertionError("no hook waits on any hail")

    def read_page(self):
        with urllib.request.urlopen(self.base + "/", timeout=5) as response:
            return response.read().decode()


def find_ship(fleet_state, name):
    return next(ship for ship in fleet_state["ships"] if ship["name"] == name)


def list_hails(fleet_state):
    return [{**hail, "ship": ship["name"]} for ship in fleet_state["ships"] for hail in ship["hails"]]


def list_pull_requests(fleet_state):
    return [pull_request for ship in fleet_state["ships"] for pull_request in ship["pull_requests"]]


def list_unread_reports(fleet_state):
    return [{**ship["report"], "ship": ship["name"]} for ship in fleet_state["ships"] if ship["report"] and ship["report"]["unread"]]


def build_event(event, session="s1", cwd="/work/projects/api", **fields):
    return {"hook_event_name": event, "session_id": session, "cwd": cwd, "transcript_path": "/dev/null", **fields}


def write_prompt(text, **fields):
    return {"type": "user", "message": {"role": "user", "content": text}, "origin": {"kind": "human"}, "isSidechain": False,
            "timestamp": "2026-12-15T09:00:00.000Z", **fields}


def write_reply(*blocks, message="m1", stop_reason="end_turn", **fields):
    """Claude Code writes one record per block, each with its message's id and stop reason."""
    return [
        {"type": "assistant", "message": {"id": message, "role": "assistant", "content": [block], "stop_reason": stop_reason},
         "isSidechain": False, "timestamp": "2026-12-15T09:01:00.000Z", **fields}
        for block in blocks
    ]


def write_text(text):
    return {"type": "text", "text": text}


def write_tool_call(name="Bash", **tool_input):
    return {"type": "tool_use", "id": "t1", "name": name, "input": tool_input}


def write_tool_result(content, **fields):
    return {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": content}]},
            "isSidechain": False, "timestamp": "2026-12-15T09:02:00.000Z", **fields}


def test_running_sessions_appear_as_ships_at_their_repo(fleet):
    fleet.set_running_sessions(
        ("s1", "checkout", "/work/projects/api/.claude/worktrees/feat-checkout", "busy"),
        ("s2", "search", "/work/projects/web/main", "idle"),
    )
    with fleet.start_bridge() as bridge:
        state = bridge.read_fleet()
        assert "agentfleet" in bridge.read_page()
    assert find_ship(state, "checkout")["state"] == "underway"
    assert find_ship(state, "search")["state"] == "standing_by"
    assert {ship["name"]: ship["repo"] for ship in state["ships"]} == {"checkout": "api", "search": "web"}
    with fleet.start_bridge() as bridge:
        since = {ship["name"]: ship["since"] for ship in bridge.read_fleet()["ships"]}
    assert all(since.values()) and since == {ship["name"]: ship["since"] for ship in state["ships"]}


def test_a_turn_ending_without_a_question_waits_as_a_report(fleet):
    fleet.set_running_sessions(("s1", "checkout", "/work/projects/api", "idle"))
    fleet.send_hook(build_event("SessionStart", source="startup"))
    fleet.send_hook(build_event("UserPromptSubmit", prompt="Add refunds to checkout\nwith partial amounts"))
    fleet.send_hook(build_event("Stop", last_assistant_message="Refunds are in, and the tests pass.", stop_hook_active=False))
    with fleet.start_bridge() as bridge:
        state = bridge.read_fleet()
        ship = find_ship(state, "checkout")
        assert ship["state"] == "reporting"
        [report] = list_unread_reports(state)
        assert report["text"] == "Refunds are in, and the tests pass."
        assert ship["line"] == "Refunds are in, and the tests pass."


def test_a_turn_ended_by_an_api_error_waits_as_a_report(fleet):
    fleet.set_running_sessions(("s1", "checkout", "/work/projects/api", "busy"))
    fleet.send_hook(build_event("UserPromptSubmit", prompt="Add refunds to checkout"))
    fleet.send_hook(build_event("StopFailure", error="rate_limit", last_assistant_message="API Error: Rate limit reached"))
    with fleet.start_bridge() as bridge:
        ship = find_ship(bridge.read_fleet(), "checkout")
    assert (ship["state"], ship["line"]) == ("reporting", "API Error: Rate limit reached")


def test_a_turn_ending_in_a_question_is_a_hail_until_you_reply(fleet):
    fleet.set_running_sessions(("s1", "checkout", "/work/projects/api", "idle"))
    fleet.send_hook(build_event("Stop", last_assistant_message="The migration is ready.\n\nShould I run it on staging now?"))
    with fleet.start_bridge() as bridge:
        state = bridge.read_fleet()
    assert find_ship(state, "checkout")["state"] == "hailing"
    [hail] = list_hails(state)
    assert hail["kind"] == "question"
    assert "Should I run it on staging now?" in hail["text"]

    fleet.send_hook(build_event("UserPromptSubmit", prompt="yes"))
    with fleet.start_bridge() as bridge:
        state = bridge.read_fleet()
    assert list_hails(state) == []


def test_a_picker_question_is_a_hail_with_its_options_until_answered(fleet):
    fleet.set_running_sessions(("s1", "checkout", "/work/projects/api", "busy"))
    questions = [{"question": "Which payment provider?", "header": "Provider", "multiSelect": False,
                  "options": [{"label": "Stripe", "description": "a"}, {"label": "Adyen", "description": "b"}]}]
    fleet.send_hook(build_event("PreToolUse", tool_name="AskUserQuestion", tool_input={"questions": questions}))
    with fleet.start_bridge() as bridge:
        state = bridge.read_fleet()
    assert find_ship(state, "checkout")["state"] == "hailing"
    [hail] = list_hails(state)
    assert hail["kind"] == "picker"
    assert hail["options"] == [{"question": "Which payment provider?", "options": ["Stripe", "Adyen"]}]

    fleet.send_hook(build_event("PostToolUse", tool_name="AskUserQuestion", tool_input={"questions": questions}, tool_response={}))
    with fleet.start_bridge() as bridge:
        assert list_hails(bridge.read_fleet()) == []


def test_an_open_picker_is_one_hail_when_claude_code_also_asks_for_permission(fleet):
    fleet.set_running_sessions(("s1", "checkout", "/work/projects/api", "busy"))
    questions = [{"question": "Which payment provider?", "header": "Provider", "multiSelect": False,
                  "options": [{"label": "Stripe", "description": "a"}, {"label": "Adyen", "description": "b"}]}]
    fleet.send_hook(build_event("PreToolUse", tool_name="AskUserQuestion", tool_input={"questions": questions}))
    fleet.send_hook(build_event("PermissionRequest", tool_name="AskUserQuestion", tool_input={"questions": questions}))
    fleet.send_hook(build_event("Notification", notification_type="permission_prompt", message="Claude needs your permission"))
    with fleet.start_bridge() as bridge:
        assert [hail["kind"] for hail in list_hails(bridge.read_fleet())] == ["picker"]


def test_a_permission_hail_names_the_command_until_it_runs_or_fails(fleet):
    fleet.set_running_sessions(("s1", "checkout", "/work/projects/api", "busy"))
    fleet.send_hook(build_event("PermissionRequest", tool_name="Bash", tool_input={"command": "make deploy\n  --env staging", "description": "Deploy"}))
    fleet.send_hook(build_event("Notification", notification_type="permission_prompt", message="Claude needs your permission to use Bash"))
    with fleet.start_bridge() as bridge:
        assert [(hail["kind"], hail["text"]) for hail in list_hails(bridge.read_fleet())] == [("permission", "Bash: make deploy")]

    fleet.send_hook(build_event(
        "PostToolUseFailure", tool_name="Bash", tool_input={"command": "make deploy\n  --env staging", "description": "Deploy"},
        error="exit status 2",
    ))
    with fleet.start_bridge() as bridge:
        assert list_hails(bridge.read_fleet()) == []


def test_a_permission_prompt_is_a_hail_until_the_next_tool_runs(fleet):
    fleet.set_running_sessions(("s1", "checkout", "/work/projects/api", "busy"))
    fleet.send_hook(build_event("Notification", notification_type="permission_prompt", message="Claude needs your permission to use Bash"))
    with fleet.start_bridge() as bridge:
        [hail] = list_hails(bridge.read_fleet())
    assert hail["kind"] == "permission"

    fleet.send_hook(build_event("PostToolUse", tool_name="Bash", tool_input={"command": "ls"}, tool_response={"stdout": ""}))
    with fleet.start_bridge() as bridge:
        assert list_hails(bridge.read_fleet()) == []


def open_pull_request(fleet, number, session="s1", cwd="/work/projects/api"):
    fleet.send_hook(build_event(
        "PostToolUse", session=session, cwd=cwd, tool_name="Bash", tool_input={"command": f"gh pr create --draft --title 'Change {number}'"},
        tool_response={"stdout": f"https://github.com/acme/{cwd.rsplit('/', 1)[1]}/pull/{number}\n", "stderr": ""},
    ))


def test_only_a_command_that_creates_a_pull_request_asks_to_dock(fleet):
    fleet.set_running_sessions(("s1", "checkout", "/work/projects/api", "idle"))
    fleet.send_hook(build_event(
        "PostToolUse", tool_name="Bash",
        tool_input={"command": "cat > test_pr.py <<'EOF'\nrun('gh pr create --draft')\nEOF\npytest -q"},
        tool_response={"stdout": "E  assert 'https://github.com/acme/api/pull/7' == ''\n1 failed\n", "stderr": ""},
    ))
    fleet.send_hook(build_event(
        "PostToolUse", tool_name="Bash", tool_input={"command": 'grep -h "gh pr create" logs/*.jsonl | tail -1'},
        tool_response={"stdout": '{"command": "gh pr create", "url": "https://github.com/acme/api/pull/8"}\n', "stderr": ""},
    ))
    with fleet.start_bridge() as bridge:
        assert find_ship(bridge.read_fleet(), "checkout")["state"] == "standing_by"
    fleet.send_hook(build_event(
        "PostToolUse", tool_name="Bash",
        tool_input={"command": "cat > body.md <<'EOF'\nRefunds.\nEOF\ngh pr create --draft --body-file body.md 2>&1 | tail -1"},
        tool_response={"stdout": "gh event listen --resource https://github.com/acme/api/pull/42 --event merged\n", "stderr": ""},
    ))
    with fleet.start_bridge() as bridge:
        ship = find_ship(bridge.read_fleet(), "checkout")
    assert ship["state"] == "docking"
    assert [pull_request["url"] for pull_request in ship["pull_requests"]] == ["https://github.com/acme/api/pull/42"]


def test_a_ship_asks_to_dock_once_its_turn_ends_with_a_pull_request_open(fleet):
    fleet.set_running_sessions(("s1", "checkout", "/work/projects/api", "busy"))
    fleet.pr_file.write_text('{"state": "OPEN", "title": "Refund part of an order"}')
    open_pull_request(fleet, 42)
    with fleet.start_bridge() as bridge:
        assert find_ship(bridge.read_fleet(), "checkout")["state"] == "underway"
    fleet.send_hook(build_event("Stop", last_assistant_message="I opened the pull request."))
    with fleet.start_bridge() as bridge:
        ship = find_ship(bridge.read_fleet(), "checkout")
    assert (ship["state"], ship["line"]) == ("docking", "PR 42: Refund part of an order")

    with fleet.start_bridge() as bridge:
        fleet.pr_file.write_text('{"state": "OPEN", "title": "Email the refund"}')
        open_pull_request(fleet, 43)
        for _ in range(80):
            [ship] = bridge.read_fleet()["ships"]
            if ship["pull_requests"][1]["text"]:
                break
            time.sleep(0.1)
        fleet.send_hook(build_event("Stop", last_assistant_message="I opened the second one."))
        [ship] = bridge.read_fleet()["ships"]
    assert [pull_request["text"] for pull_request in ship["pull_requests"]] == ["Refund part of an order", "Email the refund"]
    assert ship["line"] == "2 pull requests: 42, 43"


def test_merging_also_reads_the_report_that_names_the_pull_request(fleet):
    fleet.set_running_sessions(("s1", "checkout", "/work/projects/api", "idle"), ("s2", "search", "/work/projects/web", "idle"))
    open_pull_request(fleet, 42)
    open_pull_request(fleet, 42, session="s2", cwd="/work/projects/web")
    fleet.send_hook(build_event("Stop", last_assistant_message="Draft PR #42 is up. Still to do: the refund email."))
    fleet.send_hook(build_event("Stop", session="s2", cwd="/work/projects/web", last_assistant_message="The index is slow because of api#42."))
    fleet.pr_file.write_text('{"state": "MERGED"}')
    with fleet.start_bridge() as bridge:
        state = bridge.read_fleet()
    assert list_pull_requests(state) == []
    assert find_ship(state, "checkout")["state"] == "standing_by"
    assert find_ship(state, "search")["state"] == "reporting"


def test_a_session_that_exits_leaves_the_list(fleet):
    fleet.break_session_list()
    fleet.send_hook(build_event("SessionStart", source="startup"))
    fleet.send_hook(build_event("Stop", last_assistant_message="Refunds are in."))
    fleet.send_hook(build_event("SessionEnd", reason="prompt_input_exit"))
    with fleet.start_bridge() as bridge:
        state = bridge.read_fleet()
    assert state["ships"] == []


def test_a_session_that_dies_leaves_the_list_and_asks_to_dock_when_resumed(fleet):
    fleet.set_running_sessions(("s1", "checkout", "/work/projects/api", "idle"))
    fleet.send_hook(build_event(
        "PostToolUse", tool_name="Bash", tool_input={"command": "gh pr create --draft"},
        tool_response={"stdout": "https://github.com/acme/api/pull/42\n"},
    ))
    fleet.send_hook(build_event("Stop", last_assistant_message="Should I run it on staging now?"))
    fleet.set_running_sessions()
    with fleet.start_bridge() as bridge:
        state = bridge.read_fleet()
    assert state["ships"] == []

    fleet.set_running_sessions(("s1", "checkout", "/work/projects/api", "idle"))
    with fleet.start_bridge() as bridge:
        ship = find_ship(bridge.read_fleet(), "checkout")
    assert (ship["state"], ship["hails"]) == ("docking", [])


def test_a_permission_prompt_clears_when_the_turn_ends(fleet):
    fleet.set_running_sessions(("s1", "checkout", "/work/projects/api", "idle"))
    fleet.send_hook(build_event("Notification", notification_type="permission_prompt", message="Claude needs your permission to use Bash"))
    fleet.send_hook(build_event("Stop", last_assistant_message="The deploy failed, so I left staging as it was."))
    with fleet.start_bridge() as bridge:
        state = bridge.read_fleet()
    assert list_hails(state) == []
    assert [report["text"] for report in list_unread_reports(state)] == ["The deploy failed, so I left staging as it was."]


def test_a_numbered_question_with_options_is_a_hail(fleet):
    fleet.set_running_sessions(("s1", "checkout", "/work/projects/api", "idle"), ("s2", "search", "/work/projects/web", "idle"))
    fleet.send_hook(build_event("Stop", last_assistant_message=(
        "The release notes are updated.\n\nNothing else waits on me until the release is out.\n\n"
        "1. **Should I remove the leftover search worktree?** Its pull request has merged.\n"
        "   - **A (my pick):** leave it for that session to clean up.\n   - **B:** remove it now."
    )))
    fleet.send_hook(build_event("Stop", session="s2", cwd="/work/projects/web", last_assistant_message=(
        "**Does the order of the two deploys matter?** No. Nothing in the client sends the new header yet."
    )))
    with fleet.start_bridge() as bridge:
        state = bridge.read_fleet()
    [hail] = list_hails(state)
    assert hail["ship"] == "checkout"
    assert hail["text"].startswith("1. **Should I remove the leftover search worktree?**")
    assert hail["text"].endswith("remove it now.")
    assert [report["ship"] for report in list_unread_reports(state)] == ["search"]


def test_questions_under_a_heading_are_one_hail(fleet):
    fleet.set_running_sessions(("s1", "checkout", "/work/projects/api", "idle"), ("s2", "search", "/work/projects/web", "idle"))
    fleet.send_hook(build_event("Stop", last_assistant_message=(
        "The index is built.\n\n## Questions\n\n1. Run it on staging?\n\n2. Pick the window: tonight or Saturday."
        "\n\n## Decided\n\nKeep the old index until Monday."
    )))
    fleet.send_hook(build_event("Stop", session="s2", cwd="/work/projects/web", last_assistant_message=(
        "## Question 1: why was search slow?\n\nThe index was missing.\n\n## Question 2: is it fixed?\n\nYes, queries take 40 ms now."
    )))
    with fleet.start_bridge() as bridge:
        state = bridge.read_fleet()
    [hail] = list_hails(state)
    assert hail["ship"] == "checkout"
    assert "Pick the window" in hail["text"]
    assert "Keep the old index" not in hail["text"]
    assert [report["ship"] for report in list_unread_reports(state)] == ["search"]


def test_a_newer_report_replaces_the_one_you_have_not_read(fleet):
    fleet.set_running_sessions(("s1", "checkout", "/work/projects/api", "idle"))
    fleet.send_hook(build_event("Stop", last_assistant_message="First pass done."))
    fleet.send_hook(build_event("Stop", last_assistant_message="## Docs for [api#42](https://github.com/acme/api/pull/42)\n\n**Done** too."))
    with fleet.start_bridge() as bridge:
        ship = find_ship(bridge.read_fleet(), "checkout")
        assert (ship["state"], ship["line"]) == ("reporting", "Docs for api#42")
        assert bridge.read_report("s1", ship["report"]["id"]) == 200
        assert find_ship(bridge.read_fleet(), "checkout")["state"] == "standing_by"


def test_reading_a_ship_leaves_other_ships_and_later_reports_unread(fleet):
    fleet.set_running_sessions(("s1", "checkout", "/work/projects/api", "idle"), ("s2", "search", "/work/projects/web", "idle"))
    fleet.send_hook(build_event("Stop", session="s2", cwd="/work/projects/web", last_assistant_message="Search is fixed."))
    fleet.send_hook(build_event("Stop", last_assistant_message="Refunds are in."))
    with fleet.start_bridge() as bridge:
        shown = find_ship(bridge.read_fleet(), "checkout")["report"]
        fleet.send_hook(build_event("Stop", last_assistant_message="Arrived after you looked."))
        assert bridge.read_report("s1", shown["id"]) == 200
        state = bridge.read_fleet()
    assert {report["ship"]: report["text"] for report in list_unread_reports(state)} == {
        "checkout": "Arrived after you looked.", "search": "Search is fixed.",
    }


def test_your_next_prompt_reads_the_report_and_a_background_task_does_not(fleet):
    fleet.set_running_sessions(("s1", "checkout", "/work/projects/api", "busy"))
    fleet.send_hook(build_event("UserPromptSubmit", prompt="Add refunds to checkout\nwith partial amounts"))
    fleet.send_hook(build_event("Stop", last_assistant_message="Refunds are in."))
    for woken in ("<task-notification>\n<task-id>b1</task-id>", "Another Claude session sent a message:\n<cross-session-message from=\"x\">"):
        fleet.send_hook(build_event("UserPromptSubmit", prompt=woken))
    with fleet.start_bridge() as bridge:
        ship = find_ship(bridge.read_fleet(), "checkout")
    assert (ship["state"], ship["line"], ship["report"]["unread"]) == ("underway", "Add refunds to checkout", True)

    fleet.send_hook(build_event("UserPromptSubmit", prompt="Now the docs"))
    with fleet.start_bridge() as bridge:
        ship = find_ship(bridge.read_fleet(), "checkout")
    assert (ship["state"], ship["line"], ship["report"]["unread"]) == ("underway", "Now the docs", False)


def test_a_report_shows_while_a_background_task_keeps_the_session_busy(fleet):
    fleet.set_running_sessions(("s1", "checkout", "/work/projects/api", "busy"))
    fleet.send_hook(build_event("UserPromptSubmit", prompt="Review the refunds"))
    fleet.send_hook(build_event("Stop", last_assistant_message="Two reviewers are reading it."))
    command = {"tool_name": "Bash", "tool_input": {"command": "ls"}, "tool_response": {}}
    with fleet.start_bridge() as bridge:
        fleet.send_hook(build_event("PostToolUse", agent_id="a1", **command))
        ship = find_ship(bridge.read_fleet(), "checkout")
        assert (ship["state"], ship["line"]) == ("reporting", "Two reviewers are reading it.")
        fleet.send_hook(build_event("PostToolUse", **command))
        assert find_ship(bridge.read_fleet(), "checkout")["state"] == "underway"
        fleet.send_hook(build_event("Stop", last_assistant_message="They found nothing."))
        bridge.read_report("s1", find_ship(bridge.read_fleet(), "checkout")["report"]["id"])
    with fleet.start_bridge() as bridge:
        assert find_ship(bridge.read_fleet(), "checkout")["state"] == "underway"


@pytest.mark.parametrize("answer", [
    [build_event("UserPromptSubmit", prompt="yes")],
    [build_event("PreToolUse", tool_name="AskUserQuestion", tool_input={"questions": []}),
     build_event("PostToolUse", tool_name="AskUserQuestion", tool_input={"questions": []}, tool_response={})],
], ids=["your prompt", "a picker you answered"])
def test_a_question_outlasts_a_turn_you_did_not_start(fleet, answer):
    fleet.set_running_sessions(("s1", "checkout", "/work/projects/api", "idle"))
    fleet.send_hook(build_event("Stop", last_assistant_message="It is ready.\n\nShould I run it on staging now?"))
    fleet.send_hook(build_event("UserPromptSubmit", prompt="<task-notification>\n<task-id>b1</task-id>"))
    fleet.send_hook(build_event("Stop", last_assistant_message="The build passed.", stop_hook_active=False))
    fleet.send_hook(build_event("Stop", last_assistant_message="The build passed, and I noted it.", stop_hook_active=True))
    with fleet.start_bridge() as bridge:
        ship = find_ship(bridge.read_fleet(), "checkout")
        assert (ship["state"], ship["line"]) == ("hailing", "Should I run it on staging now?")
        for event in answer:
            fleet.send_hook(event)
        assert list_hails(bridge.read_fleet()) == []


def test_ships_are_listed_by_what_they_need_and_then_by_the_longest_wait(fleet):
    ships = [
        ("s1", "standing", "idle"), ("s2", "underway", "busy"), ("s3", "answered-search", "idle"), ("s4", "zoom-fix", "idle"),
        ("s5", "docking", "idle"), ("s6", "approve-plan", "idle"), ("s7", "yaml-deploy", "busy"),
    ]
    fleet.set_running_sessions(*((sid, name, "/work/projects/api", status) for sid, name, status in ships))
    fleet.send_hook(build_event("PermissionRequest", session="s7", tool_name="Bash", tool_input={"command": "rm -rf **/build `cat list`"}))
    fleet.send_hook(build_event("Stop", session="s4", last_assistant_message="Search is fixed."))
    open_pull_request(fleet, 42, session="s5")
    fleet.send_hook(build_event("Stop", session="s6", last_assistant_message="It is ready.\n\nShould I run it on staging now?"))
    fleet.send_hook(build_event("Stop", session="s3", last_assistant_message="Refunds are in."))
    with fleet.start_bridge() as bridge:
        state = bridge.read_fleet()
    assert [(ship["name"], ship["state"]) for ship in state["ships"]] == [
        ("yaml-deploy", "hailing"), ("approve-plan", "hailing"), ("docking", "docking"), ("zoom-fix", "reporting"),
        ("answered-search", "reporting"), ("underway", "underway"), ("standing", "standing_by"),
    ]
    assert [ship["line"] for ship in state["ships"][:2]] == ["Bash: rm -rf **/build `cat list`", "Should I run it on staging now?"]


def test_a_session_can_report_while_the_bridge_waits_on_github(fleet):
    stop = fleet.tmp_path / "stop.json"
    stop.write_text(json.dumps(build_event("Stop", session="s2", cwd="/work/projects/web", last_assistant_message="Search is fixed.")))
    (fleet.bin_dir / "gh").write_text(f'#!/bin/sh\n"{sys.executable}" "{HOOK}" < "{stop}"\ncat "$FAKE_PR_STATE_FILE"\n')
    fleet.set_running_sessions(("s1", "checkout", "/work/projects/api", "idle"), ("s2", "search", "/work/projects/web", "busy"))
    fleet.send_hook(build_event(
        "PostToolUse", tool_name="Bash", tool_input={"command": "gh pr create --draft"},
        tool_response={"stdout": "https://github.com/acme/api/pull/42\n"},
    ))
    with fleet.start_bridge() as bridge:
        state = bridge.read_fleet()
    assert [report["text"] for report in list_unread_reports(state)] == ["Search is fixed."]


def test_another_site_cannot_read_or_clear_the_bridge(fleet):
    fleet.set_running_sessions(("s1", "checkout", "/work/projects/api", "idle"), ("s2", "deploy", "/work/projects/infra", "idle"))
    fleet.send_hook(build_event("Stop", last_assistant_message="Refunds are in."))
    fleet.send_hook(build_event("Stop", session="s2", cwd="/work/projects/infra", last_assistant_message="Should I promote it to production?"))
    with fleet.start_bridge() as bridge:
        state = bridge.read_fleet()
        [report] = list_unread_reports(state)
        assert bridge.send_request("/api/fleet", headers={"Host": "attacker.example:1701"}) == 403
        assert bridge.send_request("/api/ships/s1/messages", headers={"Origin": "https://attacker.example"}) == 403
        read_report = f"/api/ships/s1/read?through={report['id']}"
        assert bridge.send_request(read_report, "POST", {"Origin": "https://attacker.example"}) == 403
        assert bridge.read_report("s1", report["id"]) == 200
        state = bridge.read_fleet()
    assert list_unread_reports(state) == []
    assert [hail["kind"] for hail in list_hails(state)] == ["question"]


def test_the_fleet_log_is_private(fleet):
    fleet.send_hook(build_event("SessionStart", source="startup"))
    assert Path(fleet.env["AGENTFLEET_HOME"]).stat().st_mode & 0o077 == 0


def test_setup_registers_the_fleet_log_once_and_no_hook_can_block_a_session(fleet):
    claude_home = fleet.tmp_path / "claude"
    claude_home.mkdir()
    old_command = f"python3 {claude_home / 'hooks' / 'list-merged-worktrees.py'}"
    (claude_home / "settings.json").write_text(json.dumps(
        {"hooks": {"UserPromptSubmit": [{"hooks": [{"type": "command", "command": old_command, "timeout": 30}]}]}}
    ))
    env = {**fleet.env, "HOME": str(fleet.tmp_path), "CLAUDE_HOME": str(claude_home)}
    for _ in range(2):
        subprocess.run([str(REPO / "setup"), "--host", "claude"], env=env, check=True, capture_output=True, text=True, timeout=60)

    hooks = json.loads((claude_home / "settings.json").read_text())["hooks"]
    registered = {
        event: [(group.get("matcher"), hook["command"]) for group in groups for hook in group["hooks"]]
        for event, groups in hooks.items()
    }
    fleet_log_matchers = {
        event: [matcher for matcher, command in pairs if "fleet-log.py" in command] for event, pairs in registered.items()
    }
    assert {event: matchers for event, matchers in fleet_log_matchers.items() if matchers} == {
        "SessionStart": [None], "UserPromptSubmit": [None], "PreToolUse": ["AskUserQuestion"], "PermissionRequest": [None],
        "PostToolUse": [None], "PostToolUseFailure": [None], "Notification": [None], "Stop": [None], "StopFailure": [None],
        "SessionEnd": [None],
    }
    [answer_hook] = [
        hook for event, groups in hooks.items() for group in groups for hook in group["hooks"]
        if "wait-for-bridge-answer.py" in hook["command"]
    ]
    assert answer_hook["command"].endswith(" || true")
    assert answer_hook["timeout"] >= 24 * 3600
    assert "wait-for-bridge-answer.py" in str(hooks["PermissionRequest"])
    assert [command for _, command in registered["UserPromptSubmit"] if "list-merged-worktrees" in command] == [
        f"{old_command} || true"
    ]

    [stop_command] = [command for _, command in registered["Stop"] if "fleet-log.py" in command]
    stop = json.dumps(build_event("Stop", last_assistant_message="Refunds are in."))
    subprocess.run(["sh", "-c", stop_command], input=stop, env=env, check=True, capture_output=True, text=True)
    fleet.set_running_sessions(("s1", "checkout", "/work/projects/api", "idle"))
    with fleet.start_bridge() as bridge:
        assert [report["text"] for report in list_unread_reports(bridge.read_fleet())] == ["Refunds are in."]

    (claude_home / "hooks" / "fleet-log.py").unlink()
    after_undo = subprocess.run(["sh", "-c", stop_command], input=stop, env=env, capture_output=True, text=True)
    assert after_undo.returncode == 0


def test_the_hook_never_fails_a_session(fleet):
    fleet.send_hook("not json")
    fleet.send_hook({"hook_event_name": "Stop"})
    assert fleet.read_decision(fleet.start_answer_hook("not json")) is None
    assert fleet.read_decision(fleet.start_answer_hook({"hook_event_name": "PermissionRequest"})) is None
    (Path(fleet.env["AGENTFLEET_HOME"]) / "fleet.db").mkdir(parents=True)
    assert fleet.send_hook(build_event("Stop", last_assistant_message="Done.")).stderr == ""


PICKER = {"questions": [
    {"question": "Which files should I create?", "header": "Files", "multiSelect": True, "options": [
        {"label": "a.txt", "description": "Create a.txt"}, {"label": "b.txt", "description": "Create b.txt"},
        {"label": "c.txt", "description": "Create c.txt"},
    ]},
    {"question": "What should the extra file be called?", "header": "Name", "multiSelect": False, "options": [
        {"label": "one.txt", "description": "A short name"}, {"label": "two.txt", "description": "Another"},
    ]},
]}
DEPLOY = {"command": "make deploy \\\n  --env production", "description": "Deploy to production"}


def test_you_answer_a_picker_from_the_bridge(fleet):
    fleet.set_running_sessions(("s1", "checkout", "/work/projects/api", "waiting"))
    fleet.send_hook(build_event("PreToolUse", tool_name="AskUserQuestion", tool_input=PICKER))
    with fleet.start_bridge() as bridge:
        waiting = fleet.start_answer_hook(build_event("PermissionRequest", tool_name="AskUserQuestion", tool_input=PICKER))
        hail = bridge.wait_for_answerable_hail()
        assert hail["request"]["tool_input"] == PICKER
        answers = {"Which files should I create?": "a.txt, c.txt", "What should the extra file be called?": "zed.txt"}
        assert bridge.answer(hail["request"]["key"], {"answers": {"Which files should I create?": "a.txt"}}) == 400
        assert bridge.answer(hail["request"]["key"], {"answers": answers}) == 200
        assert fleet.read_decision(waiting) == {"behavior": "allow", "updatedInput": {**PICKER, "answers": answers}}
        ship = find_ship(bridge.read_fleet(), "checkout")
        assert (ship["hails"], ship["state"]) == ([], "underway")


def test_you_allow_or_deny_a_command_from_the_bridge(fleet):
    fleet.set_running_sessions(("s1", "checkout", "/work/projects/api", "busy"))
    request = build_event("PermissionRequest", tool_name="Bash", tool_input=DEPLOY)
    with fleet.start_bridge() as bridge:
        fleet.send_hook(request)
        waiting = fleet.start_answer_hook(request)
        hail = bridge.wait_for_answerable_hail()
        assert hail["request"]["tool_input"]["command"] == DEPLOY["command"]
        assert bridge.answer(hail["request"]["key"], {"behavior": "deny"}) == 200
        denied = fleet.read_decision(waiting)
        assert denied["behavior"] == "deny" and "bridge" in denied["message"]
        assert list_hails(bridge.read_fleet()) == []

        fleet.send_hook(request)
        first = fleet.start_answer_hook(request)
        bridge.wait_for_answerable_hail()
        fleet.send_hook(request)
        again = fleet.start_answer_hook(request)
        assert fleet.read_decision(first) is None
        hail = bridge.wait_for_answerable_hail()
        assert len(list_hails(bridge.read_fleet())) == 1
        assert again.poll() is None
        assert bridge.answer(hail["request"]["key"], {"behavior": "allow"}) == 200
        assert fleet.read_decision(again) == {"behavior": "allow"}


def test_only_the_browser_you_paired_can_answer_or_dismiss(fleet):
    fleet.set_running_sessions(("s1", "checkout", "/work/projects/api", "busy"), ("s2", "search", "/work/projects/web", "idle"))
    request = build_event("PermissionRequest", tool_name="Bash", tool_input=DEPLOY)
    fleet.send_hook(request)
    fleet.send_hook(build_event("Stop", session="s2", cwd="/work/projects/web", last_assistant_message="Search is fixed."))
    with fleet.start_bridge(paired=False) as bridge:
        waiting = fleet.start_answer_hook(request)
        stranger = Bridge(bridge.base, None)
        assert stranger.read_fleet()["paired"] is False
        assert stranger.pair("not-the-code") == 403

        assert bridge.pair(bridge.pairing_code) == 200
        assert bridge.read_fleet()["paired"] is True
        assert stranger.pair(bridge.pairing_code) == 403
        hail = bridge.wait_for_answerable_hail()
        assert stranger.answer(hail["request"]["key"], {"behavior": "allow"}) == 403
        assert stranger.send_request(f"/api/entries/{hail['id']}/resolve", "POST") == 403
        assert stranger.read_report("s2", 99) == 403
        assert waiting.poll() is None
        assert bridge.answer(hail["request"]["key"], {"behavior": "allow"}) == 200
        assert fleet.read_decision(waiting) == {"behavior": "allow"}
    with fleet.start_bridge(paired=False) as restarted:
        restarted.key = bridge.key
        assert restarted.read_fleet()["paired"] is False
        assert restarted.read_report("s2", 99) == 403


def test_answering_in_the_terminal_stops_the_waiting_hook(fleet):
    fleet.set_running_sessions(("s1", "checkout", "/work/projects/api", "busy"))
    fleet.send_hook(build_event("PreToolUse", tool_name="AskUserQuestion", tool_input=PICKER))
    with fleet.start_bridge() as bridge:
        waiting = fleet.start_answer_hook(build_event("PermissionRequest", tool_name="AskUserQuestion", tool_input=PICKER))
        hail = bridge.wait_for_answerable_hail()
        answered = {**PICKER, "answers": {"Which files should I create?": "b.txt", "What should the extra file be called?": "one.txt"}}
        fleet.send_hook(build_event("PostToolUse", tool_name="AskUserQuestion", tool_input=answered, tool_response=answered))
        late = {"Which files should I create?": "a.txt", "What should the extra file be called?": "two.txt"}
        assert bridge.answer(hail["request"]["key"], {"answers": late}) == 409
        assert fleet.read_decision(waiting) is None
        assert list_hails(bridge.read_fleet()) == []


def test_dismissing_a_hail_leaves_it_to_the_terminal(fleet):
    fleet.set_running_sessions(("s1", "checkout", "/work/projects/api", "busy"))
    request = build_event("PermissionRequest", tool_name="Bash", tool_input=DEPLOY)
    fleet.send_hook(request)
    open_pull_request(fleet, 42)
    with fleet.start_bridge() as bridge:
        waiting = fleet.start_answer_hook(request)
        hail = bridge.wait_for_answerable_hail()
        [pull_request] = list_pull_requests(bridge.read_fleet())
        assert bridge.send_request(f"/api/entries/{hail['id']}/resolve", "POST") == 200
        assert fleet.read_decision(waiting) is None
        assert bridge.send_request(f"/api/entries/{pull_request['id']}/resolve", "POST") == 200
        assert (list_hails(bridge.read_fleet()), list_pull_requests(bridge.read_fleet())) == ([], [])


def test_a_hail_no_hook_waits_on_is_answered_in_the_terminal(fleet):
    fleet.set_running_sessions(("s1", "checkout", "/work/projects/api", "busy"))
    fleet.send_hook(build_event("PermissionRequest", tool_name="Bash", tool_input=DEPLOY))
    with fleet.start_bridge() as bridge:
        [hail] = list_hails(bridge.read_fleet())
        assert hail.get("request") is None
        assert bridge.answer(hail["request_key"], {"behavior": "allow"}) == 409


def test_the_waiting_hook_ends_with_its_session(fleet):
    request = build_event("PermissionRequest", tool_name="Bash", tool_input=DEPLOY)
    fleet.send_hook(request)
    event_file = fleet.tmp_path / "request.json"
    event_file.write_text(json.dumps(request))
    runs_hook = (
        "import subprocess, sys\n"
        f"shell = subprocess.Popen(['sh', '-c', '{sys.executable} {ANSWER_HOOK} < {event_file} || true'])\n"
        "print(shell.pid, flush=True)\nshell.wait()\n"
    )
    session = subprocess.Popen([sys.executable, "-c", runs_hook], stdout=subprocess.PIPE, text=True, env=fleet.env, start_new_session=True)
    shell_pid = int(session.stdout.readline())
    try:
        time.sleep(1)
        session.kill()
        session.wait()
        for _ in range(50):
            try:
                os.kill(shell_pid, 0)
            except ProcessLookupError:
                return
            time.sleep(0.1)
        raise AssertionError("the hook kept waiting after its session ended")
    finally:
        with suppress(ProcessLookupError):
            os.killpg(session.pid, signal.SIGKILL)


def test_an_answer_its_hook_never_collected_is_not_given_to_a_later_ask(fleet):
    fleet.set_running_sessions(("s1", "checkout", "/work/projects/api", "busy"))
    request = build_event("PermissionRequest", tool_name="Bash", tool_input=DEPLOY)
    with fleet.start_bridge() as bridge:
        fleet.send_hook(request)
        first = fleet.start_answer_hook(request)
        hail = bridge.wait_for_answerable_hail()
        first.kill()
        first.wait()
        assert bridge.answer(hail["request"]["key"], {"behavior": "allow"}) == 200

        fleet.send_hook(request)
        again = fleet.start_answer_hook(request)
        bridge.wait_for_answerable_hail()
        time.sleep(1)
        assert again.poll() is None


def test_another_tool_finishing_leaves_the_prompt_answerable(fleet):
    fleet.set_running_sessions(("s1", "checkout", "/work/projects/api", "busy"))
    request = build_event("PermissionRequest", tool_name="Bash", tool_input=DEPLOY)
    with fleet.start_bridge() as bridge:
        fleet.send_hook(request)
        waiting = fleet.start_answer_hook(request)
        bridge.wait_for_answerable_hail()
        fleet.send_hook(build_event("PostToolUse", tool_name="Read", tool_input={"file_path": "/work/projects/api/README.md"}, tool_response={}))
        time.sleep(1)
        assert waiting.poll() is None
        hail = bridge.wait_for_answerable_hail()
        assert bridge.answer(hail["request"]["key"], {"behavior": "allow"}) == 200
        assert fleet.read_decision(waiting) == {"behavior": "allow"}


def test_with_no_bridge_running_the_prompt_stays_in_the_terminal(fleet):
    request = build_event("PermissionRequest", tool_name="Bash", tool_input=DEPLOY)
    fleet.send_hook(request)
    assert fleet.read_decision(fleet.start_answer_hook(request)) is None


def test_an_unpaired_page_sees_names_and_states_only(fleet):
    fleet.set_running_sessions(("s1", "checkout", "/work/projects/api", "busy"))
    fleet.write_transcript(write_prompt("Deploy with the staging token"))
    fleet.send_hook(build_event("UserPromptSubmit", prompt="Deploy with the staging token"))
    fleet.send_hook(build_event("Stop", last_assistant_message="The token is set."))
    fleet.send_hook(build_event("PermissionRequest", tool_name="Bash", tool_input=DEPLOY))
    with fleet.start_bridge(paired=False) as bridge:
        [ship] = bridge.read_fleet()["ships"]
        assert (ship["name"], ship["repo"], ship["state"]) == ("checkout", "api", "hailing")
        assert b"deploy" not in bridge.last_body.lower() and b"token" not in bridge.last_body.lower()
        assert bridge.send_request("/api/ships/s1/messages") == 403


def test_a_second_process_asking_for_the_same_hail_leaves_it_to_the_terminal(fleet):
    fleet.set_running_sessions(("s1", "checkout", "/work/projects/api", "busy"))
    request = build_event("PermissionRequest", tool_name="Bash", tool_input=DEPLOY)
    with fleet.start_bridge() as bridge:
        fleet.send_hook(request)
        waiting = fleet.start_answer_hook(request)
        hail = bridge.wait_for_answerable_hail()
        copy = {"session_id": "s1", "tool_name": "Bash", "tool_input": DEPLOY, "entry_id": hail["id"], "nonce": "copied"}
        assert bridge.send_request("/api/waits", "POST", body=copy) == 200
        [shown] = list_hails(bridge.read_fleet())
        assert shown.get("request") is None
        assert bridge.answer(hail["request"]["key"], {"behavior": "allow"}) == 409
        time.sleep(1)
        assert waiting.poll() is None


@pytest.mark.parametrize("length", ["\u00b2", "9" * 5000, "-1"])
def test_a_malformed_body_length_is_refused(fleet, length):
    with fleet.start_bridge() as bridge:
        connection = http.client.HTTPConnection(bridge.base.removeprefix("http://"), timeout=5)
        connection.putrequest("POST", "/api/waits")
        connection.putheader("Content-Length", length)
        connection.endheaders()
        assert connection.getresponse().status == 400


def list_channel(page):
    return [(message["kind"], message.get("count") or message["text"]) for message in page["messages"]]


def test_the_channel_shows_what_was_said_and_counts_the_rest(fleet):
    fleet.set_running_sessions(("s1", "checkout", "/work/projects/api", "idle"))
    fleet.write_transcript(
        {"type": "user", "isMeta": True, "message": {"role": "user", "content": "Base directory for this skill: /skills/review"}},
        write_prompt("The session so far: refunds.", origin=None, isCompactSummary=True),
        write_prompt([{"type": "text", "text": "Add refunds [Image #1]"}, {"type": "image", "source": {"data": "aGk="}}]),
        *write_reply({"type": "thinking", "thinking": "Secret plan"}, write_text("Reading the checkout code."), write_tool_call(command="cat .env"), stop_reason="tool_use"),
        write_tool_result("STRIPE_KEY=sk_live_1"),
        *write_reply(write_tool_call("Read", file_path="/work/projects/api/refunds.py"), message="m2", stop_reason="tool_use"),
        write_tool_result("def refund(): ..."),
        write_prompt("A subagent prompt", isSidechain=True),
        {"type": "attachment", "isSidechain": False, "attachment": {"type": "queued_command", "prompt": "Partial ones too", "commandMode": "prompt", "origin": {"kind": "human"}}},
        {"type": "attachment", "isSidechain": False, "attachment": {"type": "queued_command", "prompt": "<task-notification>", "commandMode": "task-notification", "origin": {"kind": "task-notification"}}},
        *write_reply(write_text("**Refunds** are in."), message="m3"),
        write_prompt("<task-notification>\n<task-id>b1</task-id>", origin={"kind": "task-notification"}),
        *write_reply(write_text("The build passed."), message="m4"),
        write_prompt("Another Claude session sent a message:\n<cross-session-message>", origin={"kind": "peer"}, isMeta=True),
        write_prompt("<command-name>/mcp</command-name>", origin=None),
        {"type": "assistant", "message": {"id": "m5", "content": [{"type": "text"}]}},
        {"type": "user", "message": "a shape the bridge doesn't know"},
        write_prompt("<command-message>review</command-message>\n<command-name>/review</command-name>\n<command-args>--security</command-args>"),
        write_prompt("merged", origin=None),
        '{"type": "assistant", "message": {"id": "m5", "content": [{"type": "te',
    )
    with fleet.start_bridge() as bridge:
        page = bridge.read_channel()
        assert b"sk_live" not in bridge.last_body and b"Secret" not in bridge.last_body and b".env" not in bridge.last_body
    assert list_channel(page) == [
        ("prompt", "Add refunds [Image #1]"), ("note", "Reading the checkout code."), ("steps", 2), ("prompt", "Partial ones too"),
        ("reply", "**Refunds** are in."), ("event", "A background task finished"), ("reply", "The build passed."),
        ("event", "Another session sent a message"), ("prompt", "/review --security"), ("prompt", "merged"),
    ]


def test_scrolling_up_loads_the_earlier_messages_once(fleet):
    fleet.set_running_sessions(("s1", "checkout", "/work/projects/api", "idle"))
    fleet.send_hook(build_event("Stop", last_assistant_message="Answer 119"))
    fleet.write_transcript({"type": "file-history-snapshot", "snapshot": "x" * 12_000_000})
    for number in range(120):
        step = [*write_reply(write_tool_call(command="make logs"), message=f"a{number}", stop_reason="tool_use"),
                write_tool_result("x" * (5_000_000 if number == 60 else 50_000))]
        fleet.write_transcript(
            write_prompt(f"Question {number}"), *step * 3, *write_reply(write_text(f"Answer {number}"), message=f"b{number}"),
        )
    with fleet.start_bridge() as bridge:
        page = bridge.read_channel()
        shown = page["messages"]
        assert shown[-1]["text"] == "Answer 119" and len(shown) < 240
        while page["start"]:
            page = bridge.read_channel(query=f"?before={page['start']}")
            shown = page["messages"] + shown
    said = [message["text"] for message in shown if message["kind"] in ("prompt", "reply")]
    assert said == [f"{word} {number}" for number in range(120) for word in ("Question", "Answer")]
    assert [message["count"] for message in shown if message["kind"] == "steps"] == [3] * 120


def follow_channel(bridge, page):
    """What the page holds after it asks for what's new: the messages before the resume point, then the new ones."""
    newer = bridge.read_channel(query=f"?after={page['resume']}")
    assert newer["start"] == page["resume"]
    kept = [message for message in page["messages"] if message["offset"] < newer["start"]]
    return {**newer, "messages": kept + newer["messages"]}


def test_a_working_ship_adds_to_the_open_channel(fleet):
    fleet.set_running_sessions(("s1", "checkout", "/work/projects/api", "busy"))
    fleet.write_transcript(write_prompt("Add refunds"), *write_reply(write_tool_call(command="ls"), message="m1", stop_reason="tool_use"))
    explanation, ask = write_reply(write_text("Stripe is cheaper."), write_tool_call("AskUserQuestion", questions=[]), message="m2", stop_reason="tool_use")
    with fleet.start_bridge() as bridge:
        page = bridge.read_channel()
        assert list_channel(page) == [("prompt", "Add refunds"), ("steps", 1)]
        half = json.dumps(explanation)
        fleet.write_transcript(*write_reply(write_tool_call(command="pwd"), message="m1", stop_reason="tool_use"), half[:40])
        page = follow_channel(bridge, page)
        assert list_channel(page) == [("prompt", "Add refunds"), ("steps", 2)]
        fleet.write_transcript(half[40:] + "\n")
        page = follow_channel(bridge, page)
        fleet.write_transcript(ask)
        page = follow_channel(bridge, page)
        assert list_channel(page) == [("prompt", "Add refunds"), ("steps", 2), ("reply", "Stripe is cheaper.")]


def test_an_answer_given_in_the_terminal_shows_in_the_channel(fleet):
    fleet.set_running_sessions(("s1", "checkout", "/work/projects/api", "busy"))
    answers = {"Which files should I create?": "a.txt, c.txt", "What should the extra file be called?": "why not skip it?"}
    fleet.write_transcript(
        write_prompt("Create the files"), *write_reply(write_tool_call("AskUserQuestion", **PICKER), stop_reason="tool_use"),
        write_tool_result("Your questions have been answered", toolUseResult={**PICKER, "answers": answers}),
    )
    with fleet.start_bridge() as bridge:
        page = bridge.read_channel()
    assert [message["kind"] for message in page["messages"]] == ["prompt", "answer", "answer"]
    assert {message["question"]: message["text"] for message in page["messages"][1:]} == answers


def test_the_channel_falls_back_to_the_last_message_without_a_transcript(fleet):
    fleet.set_running_sessions(("s1", "checkout", "/work/projects/api", "idle"))
    fleet.send_hook(build_event("Stop", last_assistant_message="Refunds are in."))
    with fleet.start_bridge() as bridge:
        assert list_channel(bridge.read_channel()) == [("reply", "Refunds are in.")]
        assert bridge.send_request("/api/ships/..%2Fs1/messages") == 404
        assert bridge.send_request("/api/ships/unknown/messages") == 404
