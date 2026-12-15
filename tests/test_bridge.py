import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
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
    return Fleet(env, agents_file, pr_file, bin_dir, tmp_path)


class Fleet:
    def __init__(self, env, agents_file, pr_file, bin_dir, tmp_path):
        self.env, self.agents_file, self.pr_file = env, agents_file, pr_file
        self.bin_dir, self.tmp_path = bin_dir, tmp_path

    def set_running_sessions(self, *sessions):
        self.agents_file.write_text(json.dumps([
            {"sessionId": sid, "name": name, "cwd": cwd, "status": status, "kind": "interactive", "pid": 1, "startedAt": 0}
            for sid, name, cwd, status in sessions
        ]))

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

    def send_request(self, path, method="GET", headers=None):
        request = urllib.request.Request(self.base + path, method=method, headers=headers or {})
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status
        except urllib.error.HTTPError as error:
            return error.code

    def mark_all_read(self, through_id):
        return self.send_request(f"/api/reports/resolve?through={through_id}", "POST", {"Origin": self.base})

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


def test_an_open_picker_is_one_hail_when_claude_code_also_asks_for_permission(fleet):
    fleet.set_running_sessions(("s1", "checkout", "/work/projects/api", "busy"))
    questions = [{"question": "Which payment provider?", "header": "Provider", "multiSelect": False,
                  "options": [{"label": "Stripe", "description": "a"}, {"label": "Adyen", "description": "b"}]}]
    fleet.send_hook(build_event("PreToolUse", tool_name="AskUserQuestion", tool_input={"questions": questions}))
    fleet.send_hook(build_event("PermissionRequest", tool_name="AskUserQuestion", tool_input={"questions": questions}))
    fleet.send_hook(build_event("Notification", notification_type="permission_prompt", message="Claude needs your permission"))
    with fleet.start_bridge() as bridge:
        assert [hail["kind"] for hail in bridge.read_fleet()["hails"]] == ["picker"]


def test_a_permission_hail_names_the_command_until_it_runs_or_fails(fleet):
    fleet.set_running_sessions(("s1", "checkout", "/work/projects/api", "busy"))
    fleet.send_hook(build_event("PermissionRequest", tool_name="Bash", tool_input={"command": "make deploy\n  --env staging", "description": "Deploy"}))
    fleet.send_hook(build_event("Notification", notification_type="permission_prompt", message="Claude needs your permission to use Bash"))
    with fleet.start_bridge() as bridge:
        assert [(hail["kind"], hail["text"]) for hail in bridge.read_fleet()["hails"]] == [("permission", "Bash: make deploy")]

    fleet.send_hook(build_event("PostToolUseFailure", tool_name="Bash", tool_input={"command": "make deploy"}, error="exit status 2"))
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
        tool_input={"command": "cat > test_pr.py <<'EOF'\nrun('gh pr create --draft')\nEOF\npytest -q"},
        tool_response={"stdout": "E  assert 'https://github.com/acme/api/pull/7' == ''\n1 failed\n", "stderr": ""},
    ))
    fleet.send_hook(build_event(
        "PostToolUse", tool_name="Bash", tool_input={"command": 'grep -h "gh pr create" logs/*.jsonl | tail -1'},
        tool_response={"stdout": '{"command": "gh pr create", "url": "https://github.com/acme/api/pull/8"}\n', "stderr": ""},
    ))
    with fleet.start_bridge() as bridge:
        assert bridge.read_fleet()["hails"] == []
    fleet.send_hook(build_event(
        "PostToolUse", tool_name="Bash",
        tool_input={"command": "cat > body.md <<'EOF'\nRefunds.\nEOF\ngh pr create --draft --body-file body.md 2>&1 | tail -1"},
        tool_response={"stdout": "gh event listen --resource https://github.com/acme/api/pull/42 --event merged\n", "stderr": ""},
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


def test_the_message_naming_a_pull_request_goes_on_its_hail(fleet):
    fleet.set_running_sessions(("s1", "checkout", "/work/projects/api", "idle"))
    for number in (4, 42):
        fleet.send_hook(build_event(
            "PostToolUse", tool_name="Bash",
            tool_input={"command": f"gh pr create --draft --title 'Change {number}'"},
            tool_response={"stdout": f"https://github.com/acme/api/pull/{number}\n", "stderr": ""},
        ))
    linked = "I've opened draft PR #42: https://github.com/acme/api/pull/42\n\nStill to do: the refund email."
    short = "I fixed the review findings on api#4. Still to do: one more test."
    fleet.send_hook(build_event("Stop", last_assistant_message=linked))
    fleet.send_hook(build_event("Stop", last_assistant_message=short))
    fleet.send_hook(build_event("Stop", last_assistant_message="#42 is live on staging."))
    fleet.send_hook(build_event("Stop", last_assistant_message="The search fix in web#42 is unrelated."))
    with fleet.start_bridge() as bridge:
        state = bridge.read_fleet()
    assert [(hail["url"][-2:], hail["text"]) for hail in state["hails"]] == [("/4", short), ("42", "#42 is live on staging.")]
    assert [report["text"] for report in state["reports"]] == ["The search fix in web#42 is unrelated."]


def test_a_session_that_exits_leaves_orbit_with_its_report(fleet):
    fleet.break_session_list()
    fleet.send_hook(build_event("SessionStart", source="startup"))
    fleet.send_hook(build_event("Stop", last_assistant_message="Refunds are in."))
    fleet.send_hook(build_event("SessionEnd", reason="prompt_input_exit"))
    with fleet.start_bridge() as bridge:
        state = bridge.read_fleet()
    assert state["ships"] == []
    assert state["reports"] == []


def test_a_session_that_dies_without_ending_leaves_only_its_pull_request(fleet):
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
    assert [hail["kind"] for hail in state["hails"]] == ["pr"]


def test_a_permission_prompt_clears_when_the_turn_ends(fleet):
    fleet.set_running_sessions(("s1", "checkout", "/work/projects/api", "idle"))
    fleet.send_hook(build_event("Notification", notification_type="permission_prompt", message="Claude needs your permission to use Bash"))
    fleet.send_hook(build_event("Stop", last_assistant_message="The deploy failed, so I left staging as it was."))
    with fleet.start_bridge() as bridge:
        state = bridge.read_fleet()
    assert state["hails"] == []
    assert [report["text"] for report in state["reports"]] == ["The deploy failed, so I left staging as it was."]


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
    [hail] = state["hails"]
    assert hail["ship"] == "checkout"
    assert hail["text"].startswith("1. **Should I remove the leftover search worktree?**")
    assert hail["text"].endswith("remove it now.")
    assert [report["ship"] for report in state["reports"]] == ["search"]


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
    [hail] = state["hails"]
    assert hail["ship"] == "checkout"
    assert "Pick the window" in hail["text"]
    assert "Keep the old index" not in hail["text"]
    assert [report["ship"] for report in state["reports"]] == ["search"]


def test_each_report_stays_until_you_mark_it_read(fleet):
    fleet.set_running_sessions(("s1", "checkout", "/work/projects/api", "idle"), ("s2", "search", "/work/projects/web", "idle"))
    fleet.send_hook(build_event("Stop", last_assistant_message="First pass done."))
    fleet.send_hook(build_event("UserPromptSubmit", prompt="Now the docs"))
    fleet.send_hook(build_event("Stop", last_assistant_message="Docs done too."))
    fleet.send_hook(build_event("Stop", session="s2", cwd="/work/projects/web", last_assistant_message="Search is fixed."))
    with fleet.start_bridge() as bridge:
        state = bridge.read_fleet()
        assert [report["text"] for report in state["reports"]] == ["Search is fixed.", "Docs done too.", "First pass done."]
        assert find_ship(state, "checkout")["state"] == "report"
        fleet.send_hook(build_event("Stop", last_assistant_message="Arrived after you looked."))
        assert bridge.mark_all_read(state["reports"][0]["id"]) == 200
        state = bridge.read_fleet()
    assert [report["text"] for report in state["reports"]] == ["Arrived after you looked."]
    assert find_ship(state, "search")["state"] == "idle"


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
    assert [report["text"] for report in state["reports"]] == ["Search is fixed."]


def test_another_site_cannot_read_or_clear_the_bridge(fleet):
    fleet.set_running_sessions(("s1", "checkout", "/work/projects/api", "idle"), ("s2", "deploy", "/work/projects/infra", "idle"))
    fleet.send_hook(build_event("Stop", last_assistant_message="Refunds are in."))
    fleet.send_hook(build_event("Stop", session="s2", cwd="/work/projects/infra", last_assistant_message="Should I promote it to production?"))
    with fleet.start_bridge() as bridge:
        state = bridge.read_fleet()
        [report], [hail] = state["reports"], state["hails"]
        assert bridge.send_request("/api/fleet", headers={"Host": "attacker.example:1701"}) == 403
        resolve_report = f"/api/entries/{report['id']}/resolve"
        assert bridge.send_request(resolve_report, "POST", {"Origin": "https://attacker.example"}) == 403
        assert bridge.send_request(f"/api/entries/{hail['id']}/resolve", "POST", {"Origin": bridge.base}) == 404
        assert bridge.send_request(resolve_report, "POST", {"Origin": bridge.base}) == 200
        state = bridge.read_fleet()
    assert state["reports"] == []
    assert [hail["kind"] for hail in state["hails"]] == ["question"]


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
        "PostToolUse": [None], "PostToolUseFailure": [None], "Notification": [None], "Stop": [None], "SessionEnd": [None],
    }
    assert [command for _, command in registered["UserPromptSubmit"] if "list-merged-worktrees" in command] == [
        f"{old_command} || true"
    ]

    [stop_command] = [command for _, command in registered["Stop"] if "fleet-log.py" in command]
    stop = json.dumps(build_event("Stop", last_assistant_message="Refunds are in."))
    subprocess.run(["sh", "-c", stop_command], input=stop, env=env, check=True, capture_output=True, text=True)
    fleet.set_running_sessions(("s1", "checkout", "/work/projects/api", "idle"))
    with fleet.start_bridge() as bridge:
        assert [report["text"] for report in bridge.read_fleet()["reports"]] == ["Refunds are in."]

    (claude_home / "hooks" / "fleet-log.py").unlink()
    after_undo = subprocess.run(["sh", "-c", stop_command], input=stop, env=env, capture_output=True, text=True)
    assert after_undo.returncode == 0


def test_the_hook_never_fails_a_session(fleet):
    fleet.send_hook("not json")
    fleet.send_hook({"hook_event_name": "Stop"})
    (Path(fleet.env["AGENTFLEET_HOME"]) / "fleet.db").mkdir(parents=True)
    assert fleet.send_hook(build_event("Stop", last_assistant_message="Done.")).stderr == ""
