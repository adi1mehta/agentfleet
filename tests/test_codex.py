"""The Codex sessions you open yourself on the bridge. The stand-in holds its lock file, writes its transcript and runs the hooks as Codex 0.154.0 does."""
import json
import os
import pty
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

import test_bridge
from test_bridge import HOOK, expect_text, find_ship, list_hails, list_reports, list_steps, open_mission, start_two_ships

fleet, open_page = test_bridge.fleet, test_bridge.open_page

SESSION, LATER_SESSION = "019b7c00-5a10-7f31-8069-7dc3158d68aa", "019b7c00-5a11-7ab0-9c11-40c8f2d6b7ef"
NAME, LATER_NAME = "codex-68aa", "codex-b7ef"
HOLD_LOCKS = """
import fcntl, os, sys, termios
if os.isatty(0):
    fcntl.ioctl(0, termios.TIOCSCTTY, 0)
held = []
for path in iter(sys.stdin.readline, ""):
    held.append(open(path.strip(), "a"))
    fcntl.flock(held[-1], fcntl.LOCK_EX)
    print("held", flush=True)
"""


class Codex:
    """One Codex process, with the session it opened and those it opens later."""

    def __init__(self, fleet, cwd, source="cli"):
        self.fleet, self.cwd, self.source, self.home = fleet, cwd, source, Path(fleet.env["CODEX_HOME"])
        self.lock_folder = self.home / "thread-writer-locks"
        self.lock_folder.mkdir(parents=True, exist_ok=True)
        (self.lock_folder / ".coordination.lock").touch()
        cwd.mkdir(parents=True, exist_ok=True)
        self.keyboard, terminal = pty.openpty() if source == "cli" else (None, subprocess.PIPE)
        self.process = subprocess.Popen(
            [sys.executable, "-c", HOLD_LOCKS], cwd=cwd, stdin=terminal, stdout=subprocess.PIPE, text=True, start_new_session=True,
        )
        fleet.waiting_hooks.append(self.process)
        self.sessions = []

    def open_session(self, session=SESSION):
        path = f"{self.lock_folder / session}.lock\n"
        if self.keyboard:
            os.write(self.keyboard, path.encode())
        else:
            self.process.stdin.write(path)
            self.process.stdin.flush()
        assert self.process.stdout.readline() == "held\n"
        self.sessions.append(session)
        return self

    def find_rollout(self, session):
        return self.home / "sessions" / "2026" / "12" / "15" / f"rollout-2026-12-15T09-00-00-{session}.jsonl"

    def write(self, *records, session=SESSION, source=None):
        """Append records; the first line says where the session came from, and Codex writes none before the first prompt."""
        path = self.find_rollout(session)
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            records = [("session_meta", {"id": session, "cwd": str(self.cwd), "source": source or self.source, "cli_version": "0.154.0"}), *records]
        with open(path, "a") as rollout:
            for kind, payload in records:
                rollout.write(json.dumps({"timestamp": "2026-12-15T09:01:00.000Z", "type": kind, "payload": payload}) + "\n")
        return path

    def run_hook(self, name, session=SESSION, **fields):
        path = self.find_rollout(session)
        event = {"hook_event_name": name, "session_id": session, "cwd": str(self.cwd), "transcript_path": str(path) if path.exists() else None,
                 "model": "gpt-6", "permission_mode": "default", "turn_id": "turn-1", **fields}
        ran = subprocess.run([sys.executable, str(HOOK), "codex"], input=json.dumps(event), capture_output=True, text=True, env=self.fleet.env, timeout=10)
        assert (ran.returncode, ran.stdout, ran.stderr) == (0, "", ""), "Codex gives the session what the hook prints"

    def type_prompt(self, text, session=SESSION):
        new = not self.find_rollout(session).exists()
        self.write(start_turn(), write_prompt(text), session=session)
        if new:
            self.run_hook("SessionStart", session, source="startup")
        self.run_hook("UserPromptSubmit", session, prompt=text)

    def end_turn(self, text, session=SESSION):
        self.write(write_reply(text), ("event_msg", {"type": "task_complete", "turn_id": "turn-1", "last_agent_message": text}), session=session)
        self.run_hook("Stop", session, stop_hook_active=False, last_assistant_message=text)

    def press_escape(self):
        self.write(("event_msg", {"type": "turn_aborted", "turn_id": "turn-1", "reason": "interrupted"}))
        self.run_hook("Interrupt")

    def quit(self):
        for session in self.sessions:
            self.run_hook("SessionEnd", session, reason="other")
            (self.lock_folder / f"{session}.lock").unlink()
        self.crash()

    def crash(self):
        os.killpg(self.process.pid, signal.SIGKILL)
        os.close(self.keyboard)  # The system keeps a killed terminal program around until its output is read.
        self.process.wait(timeout=5)


def start_turn():
    return "event_msg", {"type": "task_started", "turn_id": "turn-1"}


def write_item(kind, **fields):
    return "event_msg", {"type": "item_completed", "turn_id": "turn-1", "item": {"type": kind, "id": "item-1", **fields}}


def write_prompt(text):
    return write_item("UserMessage", content=[{"type": "text", "text": text, "text_elements": []}])


def write_reply(text, phase="final_answer"):
    return write_item("AgentMessage", content=[{"type": "Text", "text": text}], phase=phase)


def write_call(command):
    return "response_item", {"type": "function_call", "name": "exec_command", "call_id": "call_1", "arguments": json.dumps({"cmd": command})}


@pytest.fixture
def codex(fleet):
    return Codex(fleet, fleet.tmp_path / "work" / "api")


def wait_for_state(bridge, state, name=NAME):
    """Read the fleet until the ship is in the state, or gone for None, and still is after the next check of the sessions."""
    def read_state():
        return next((ship["state"] for ship in bridge.read_fleet()["ships"] if ship["name"] == name), None)
    for _ in range(80):
        if read_state() == state:
            time.sleep(1.2)
            assert read_state() == state
            return
        time.sleep(0.1)
    raise AssertionError(f"{name} is {read_state()}, not {state}")


def list_ships(bridge):
    time.sleep(1.2)
    return sorted(ship["name"] for ship in bridge.read_fleet()["ships"])


@pytest.mark.parametrize("leave", ["quit", "crash"])
def test_a_codex_terminal_is_a_ship_from_when_it_opens_until_it_closes(fleet, codex, leave):
    with fleet.start_bridge() as bridge:
        codex.open_session()
        wait_for_state(bridge, "standing_by")
        ship = find_ship(bridge.read_fleet(), NAME)
        assert (ship["repo"], ship["runtime"], ship["listening"]) == ("api", "codex", False)
        codex.type_prompt("Add refunds to checkout")
        wait_for_state(bridge, "underway")
        codex.end_turn("Refunds are in, and the tests pass.")
        wait_for_state(bridge, "reporting")
        assert [report["text"] for report in list_reports(bridge.read_fleet())] == ["Refunds are in, and the tests pass."]
        getattr(codex, leave)()
        wait_for_state(bridge, None)


def test_a_codex_ship_has_the_name_codex_gave_the_session(fleet, codex):
    codex.open_session()
    (codex.home / "session_index.jsonl").write_text("".join(
        json.dumps({"id": session, "thread_name": name, "updated_at": "2026-12-15T09:00:00Z"}) + "\n"
        for session, name in ((SESSION, "Refunds"), (LATER_SESSION, "Search"), (SESSION, "Partial refunds"))
    ))
    with fleet.start_bridge() as bridge:
        bridge.wait_for_ship("Partial refunds")


def test_codex_sessions_show_their_state_before_you_trust_the_hooks(fleet, codex):
    codex.open_session().write(start_turn(), write_prompt("Add refunds"))
    with fleet.start_bridge() as bridge:
        wait_for_state(bridge, "underway")
        codex.write(write_reply("Done."), ("event_msg", {"type": "task_complete", "turn_id": "turn-1"}))
        wait_for_state(bridge, "standing_by")


def test_a_codex_turn_ended_by_an_api_error_or_esc_stands_by(fleet, codex):
    with fleet.start_bridge() as bridge:
        codex.open_session().type_prompt("Add refunds")
        wait_for_state(bridge, "underway")
        # Codex runs no hook when the model's server refuses the turn.
        codex.write(("event_msg", {"type": "task_complete", "turn_id": "turn-1", "last_agent_message": None, "error": {"message": "Rate limit reached"}}))
        wait_for_state(bridge, "standing_by")
        assert bridge.read_channel(SESSION)["messages"][-1]["text"] == "The turn ended on an error: Rate limit reached"
        codex.type_prompt("Try again")
        wait_for_state(bridge, "underway")
        codex.press_escape()
        wait_for_state(bridge, "standing_by")


def test_a_codex_turn_that_ends_on_a_question_is_a_hail(fleet, codex):
    codex.open_session().type_prompt("Add refunds")
    codex.end_turn("Refunds are in. Should partial refunds count too?")
    with fleet.start_bridge() as bridge:
        wait_for_state(bridge, "hailing")
        assert [hail["text"] for hail in list_hails(bridge.read_fleet())] == ["Refunds are in. Should partial refunds count too?"]


@pytest.mark.parametrize("answer", ["approve", "escape"])
def test_a_codex_approval_is_a_hail_answered_in_the_terminal(fleet, codex, answer):
    call = {"tool_name": "Bash", "tool_input": {"command": "git push"}}
    with fleet.start_bridge() as bridge:
        codex.open_session().type_prompt("Push it")
        codex.run_hook("PreToolUse", **call, tool_use_id="call_1")
        codex.run_hook("PermissionRequest", tool_name="Bash", tool_input={**call["tool_input"], "description": "May I push?"})
        wait_for_state(bridge, "hailing")
        [hail] = list_hails(bridge.read_fleet())
        assert (hail["text"], hail.get("request")) == ("Bash: git push", None)
        if answer == "approve":
            codex.run_hook("PostToolUse", **call, tool_use_id="call_1", tool_response="Everything up-to-date")
            wait_for_state(bridge, "underway")
        else:
            codex.press_escape()
            wait_for_state(bridge, "standing_by")
        assert list_hails(bridge.read_fleet()) == []


def test_codex_exec_runs_stay_off_the_bridge(fleet, codex):
    review = Codex(fleet, codex.cwd, source="exec").open_session()
    review.type_prompt("Review the diff")
    review.run_hook("PreToolUse", tool_name="Bash", tool_input={"command": "git diff"}, tool_use_id="call_1")
    helper = review.write(source={"subagent": {"thread_spawn": {"parent_thread_id": SESSION}}}, session=LATER_SESSION)
    review.open_session(LATER_SESSION).run_hook(
        "PostToolUse", transcript_path=str(helper), agent_id=LATER_SESSION, agent_type="default", tool_name="Bash", tool_input={"command": "git diff"}, tool_response="",
    )
    review.end_turn("No findings.")
    with fleet.start_bridge() as bridge:
        assert list_ships(bridge) == [] and list_reports(bridge.read_fleet()) == []


@pytest.mark.parametrize("source, lock_age", [("exec", 60), ("cli", -60)], ids=["run by a script", "just started in a terminal"])
def test_an_exec_run_that_has_written_nothing_yet_is_no_ship(fleet, codex, source, lock_age):
    opened = Codex(fleet, codex.cwd, source=source).open_session()
    os.utime(opened.lock_folder / f"{SESSION}.lock", (time.time() - lock_age,) * 2)
    with fleet.start_bridge() as bridge:
        assert list_ships(bridge) == []


def test_a_session_of_the_codex_server_is_a_ship(fleet, codex):
    server = Codex(fleet, codex.cwd, source="vscode").open_session()
    server.type_prompt("Add refunds")
    server.open_session(LATER_SESSION).type_prompt("Add search", session=LATER_SESSION)
    with fleet.start_bridge() as bridge:
        assert list_ships(bridge) == [NAME, LATER_NAME]


def test_a_codex_subagent_works_under_its_ship(fleet, codex):
    codex.open_session().type_prompt("Add refunds")
    codex.end_turn("Refunds are in.")
    helper = codex.write(start_turn(), source={"subagent": {"thread_spawn": {"parent_thread_id": SESSION}}}, session=LATER_SESSION)
    codex.open_session(LATER_SESSION)
    agent = {"transcript_path": str(helper), "agent_id": LATER_SESSION, "agent_type": "default"}
    with fleet.start_bridge() as bridge:
        # The prompt its parent wrote is not yours, so it reads no report.
        codex.run_hook("UserPromptSubmit", prompt="Check the totals", **agent)
        wait_for_state(bridge, "reporting")
        assert list_ships(bridge) == [NAME]


def test_slash_new_replaces_the_ship_and_resume_brings_it_back(fleet, codex):
    with fleet.start_bridge() as bridge:
        codex.open_session().type_prompt("Add refunds")
        codex.end_turn("Refunds are in.")
        wait_for_state(bridge, "reporting")
        codex.open_session(LATER_SESSION)  # Codex holds both locks until it closes.
        wait_for_state(bridge, None)
        assert list_ships(bridge) == [LATER_NAME]
        codex.type_prompt("And partial ones")
        assert list_ships(bridge) == [NAME]


@pytest.mark.parametrize("broken", ["lock folder", "lsof"])
def test_a_codex_ship_stays_while_its_lock_files_cannot_be_read(fleet, codex, broken):
    with fleet.start_bridge() as bridge:
        codex.open_session().type_prompt("Add refunds")
        wait_for_state(bridge, "underway")
        if broken == "lsof":
            stand_in = fleet.bin_dir / "lsof"
            stand_in.write_text("#!/bin/sh\necho 'lsof: cannot read the process table' >&2\nexit 1\n")
            stand_in.chmod(0o755)
        else:
            codex.lock_folder.rename(codex.home / "moved-locks")
        wait_for_state(bridge, "underway")


def list_said(page):
    return [(message["kind"], message.get("text", message.get("count"))) for message in page["messages"]]


OLDER_SHAPES = [
    ("event_msg", {"type": "user_message", "message": "Add refunds", "images": []}),
    ("event_msg", {"type": "agent_message", "message": "Reading the checkout.", "phase": "commentary"}),
    write_call("ls"), write_call("cat checkout.py"),
    ("event_msg", {"type": "agent_message", "message": "Refunds are in.", "phase": "final_answer"}),
]
SHAPES = [
    ("response_item", {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "<environment_context>zsh</environment_context>"}]}),
    write_prompt("Add refunds"),
    ("response_item", {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "Add refunds"}]}),
    write_reply("Reading the checkout.", phase="commentary"),
    write_call("ls"), write_item("CommandExecution", command=["ls"]), write_call("cat checkout.py"), write_item("Reasoning", summary_text=[]),
    write_reply("Refunds are in."),
]


@pytest.mark.parametrize("records", [SHAPES, OLDER_SHAPES], ids=["0.154", "0.142"])
def test_a_codex_conversation_shows_what_you_and_codex_said(fleet, codex, records):
    codex.open_session().write(*records)
    with fleet.start_bridge() as bridge:
        bridge.wait_for_ship(NAME)
        page = bridge.read_channel(SESSION)
        assert list_said(page) == [("prompt", "Add refunds"), ("note", "Reading the checkout."), ("steps", 2), ("reply", "Refunds are in.")]
        codex.write(start_turn(), write_prompt("Now the changelog"), write_call("git log"))
        later = bridge.read_channel(SESSION, f"?after={page['resume']}")
        assert list_said(later) == [("reply", "Refunds are in."), ("prompt", "Now the changelog"), ("steps", 1)]


def test_what_you_typed_in_codex_is_among_the_briefings_directions(fleet, codex):
    codex.open_session()
    for number in range(2):
        codex.type_prompt(f"Add refund rule {number}")
        codex.end_turn(f"Rule {number} is in.")
    with fleet.start_bridge() as bridge:
        bridge.wait_for_ship(NAME)
        bridge.update_briefing(SESSION)
        for _ in range(80):
            if fleet.read_model_calls():
                break
            time.sleep(0.1)
        assert "Add refund rule 1" in json.dumps(fleet.read_model_calls()[0])


def run_step_command(codex, *args, **env):
    fleet_env = {key: value for key, value in codex.fleet.env.items() if key not in ("CLAUDE_CODE_SESSION_ID", "CODEX_SESSION_ID")}
    ran = subprocess.run(["agentfleet", *args], capture_output=True, text=True, env={**fleet_env, **env}, cwd=codex.cwd, timeout=10)
    return ran.returncode, ran.stdout + ran.stderr


STEP = ("step", "Revoke the test API key", "--how", "Open the dashboard", "--check", "The key is gone")


def test_a_codex_session_waits_on_the_step_it_files(fleet, codex):
    codex.open_session().type_prompt("Rotate the key")
    status, printed = run_step_command(codex, *STEP, CODEX_SESSION_ID=SESSION)
    assert status == 0 and "Filed as step" in printed and "gets an order" not in printed and "you get an order" not in printed
    assert "`agentfleet steps`" in printed
    with fleet.start_bridge() as bridge:
        assert list_ships(bridge) == [NAME]
        [step] = list_steps(bridge.read_fleet())
        assert [(waiter["ship"], waiter["running"], waiter["listening"]) for waiter in step["waiters"]] == [(NAME, True, False)]
        assert bridge.finish_step(step) == 200 and json.loads(bridge.last_body) == {"checked_by": []}


def test_a_claude_session_files_the_step_when_codex_started_it(fleet, codex):
    start_two_ships(fleet)
    assert run_step_command(codex, *STEP, CODEX_SESSION_ID=SESSION, CLAUDE_CODE_SESSION_ID="s1")[0] == 0
    with fleet.start_bridge() as bridge:
        [step] = list_steps(bridge.read_fleet())
    assert [waiter["session_id"] for waiter in step["waiters"]] == ["s1"]


def test_a_codex_ship_is_offered_nothing_the_bridge_cannot_do(fleet, codex):
    start_two_ships(fleet)
    assert fleet.run_command("mission", "Refunds")[0] == 0
    codex.open_session().type_prompt("Add refunds")
    for command in (("mission", "Search"), ("mission", "join", "Refunds"), ("worker", "api", "Fix it")):
        status, printed = run_step_command(codex, *command, CODEX_SESSION_ID=SESSION)
        assert status == 1 and "Only a Claude Code session" in printed
    with fleet.start_bridge() as bridge:
        bridge.wait_for_ship(NAME)
        [mission] = bridge.read_fleet()["missions"]
        assert bridge.order("Also the changelog", SESSION) == 409
        assert bridge.send_request(f"/api/ships/{SESSION}/stop", "POST", body={}) == 409
        assert bridge.bring_ship(mission, SESSION) == 409
        assert bridge.send_request(f"/api/ships/{SESSION}/ships", "POST", body={"session_id": "s2"}) == 409
        assert [len(each["ships"]) for each in bridge.read_fleet()["missions"]] == [1]


def test_the_page_marks_a_codex_ship_and_shows_no_button_that_does_nothing(fleet, codex, open_page):
    codex.open_session().type_prompt("Push it")
    codex.end_turn("It is ready to push.")
    with fleet.start_bridge(paired=False) as bridge:
        bridge.wait_for_ship(NAME)
        with open_page(bridge) as page:
            open_mission(page, NAME)
            expect_text(page.locator("#strip .fleet-group"), "Codex")
            expect_text(page.locator("#card .mission-line, #card .hint").first, "One Codex session at api.")
            expect_text(page.locator(".ship-chip"), "Codex session at api")
            assert page.get_by_role("button", name="Add a ship").count() == 0
            expect_text(page.locator("#order-box"), "Codex takes no orders from the bridge")
            assert page.locator("#order-box textarea, #order-box button").count() == 0
            page.locator("[data-field=talk]").click()
            expect_text(page.locator("#conversation"), "It is ready to push.")
            expect_text(page.locator("#reader-heading"), "Codex")
            assert page.locator("#reader-heading button").all_inner_texts() == ["Close the conversation"]
            codex.run_hook("PermissionRequest", tool_name="Bash", tool_input={"command": "git push", "description": "May I?"})
            page.locator("[data-field=close-talk]").click()
            expect_text(page.locator("#card"), "Answer it in the terminal")
            assert page.locator("#card .actions button").all_inner_texts() == ["Dismiss", "Open the conversation"]
