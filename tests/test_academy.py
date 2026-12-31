import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "bridge"))
import serve  # noqa: E402
import transcript  # noqa: E402

MISSION = {"name": "Refunds", "mission": "Refunds", "lead": "Refunds lead", "repos": "api (/work/projects/api)"}


def build_prompt(text, origin="human", **fields):
    return {"type": "user", "message": {"role": "user", "content": text}, "origin": {"kind": origin}, **fields}


def build_order(introduction, text):
    return build_prompt(
        "<task-notification>\n<summary>Stop hook feedback</summary>\n</task-notification>\n<system-reminder>\n"
        f'Stop hook blocking error from command "UserPromptSubmit": {introduction}\n\n{text}\n</system-reminder>', "task-notification",
    )


def build_attachment(**attachment):
    return {"type": "attachment", "attachment": attachment}


def write_transcript(home, cwd, *records):
    path = home / ".claude" / "projects" / re.sub(r"[/.]", "-", cwd) / "0a1b2c3d-session.jsonl"
    path.parent.mkdir(parents=True)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    path.write_text("".join(json.dumps({"timestamp": now, "cwd": cwd, **record}) + "\n" for record in records))


def extract_messages(home):
    since, out, temp = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d"), home / "out", home / "temp"
    temp.mkdir()
    env = {**os.environ, "HOME": str(home), "AGENTFLEET_HOME": str(home / "fleet"), "TMPDIR": str(temp)}
    run = subprocess.run(
        [sys.executable, "-I", str(REPO / "skills/academy/extract.py"), "--since", since, "--out", str(out)], capture_output=True, text=True, env=env, timeout=30,
    )
    assert run.returncode == 0, run.stderr
    return [part.split("\n", 1)[1].strip() for path in sorted(out.iterdir()) for part in path.read_text().split("--- ")[1:]]


def test_academy_reads_everything_you_typed(tmp_path):
    write_transcript(
        tmp_path, "/work/projects/api",
        build_prompt("Stop rewriting pushed commits."),
        build_attachment(type="queued_command", prompt="Use a worktree for this.", origin={"kind": "human"}),
        build_order(transcript.ORDER_INTRODUCTION, "Did you run review?"),
        build_attachment(type="hook_additional_context", content=[f"{transcript.ORDER_BETWEEN_TOOLS_INTRODUCTION}\n\nToo many comments."]),
        build_prompt("<command-message>review</command-message>\n<command-name>/review</command-name>\n<command-args>42</command-args>"),
        build_prompt(serve.LEAD_PROMPT.format(what="Build refunds.", **MISSION)),
        build_prompt(serve.SHIP_PROMPT.format(what="Add the refund button.", **MISSION) + "\n\nScreenshots: /tmp/a.png"),
    )
    assert extract_messages(tmp_path) == [
        "Stop rewriting pushed commits.", "Use a worktree for this.", "Did you run review?", "Too many comments.", "/review 42", "Build refunds.", "Add the refund button.",
    ]


def test_academy_skips_what_the_bridge_and_other_sessions_wrote(tmp_path):
    write_transcript(
        tmp_path, "/work/projects/api",
        build_prompt(serve.WORKER_PROMPT.format(task="Add the refund button.", **MISSION)),
        build_prompt(transcript.RESUME_PROMPT),
        build_order(transcript.ORDER_INTRODUCTION, serve.CHECK_ORDER.format(quote="> Revoke the key")),
        build_order(transcript.TELL_INTRODUCTION, "From Refunds lead:\n> Keep the old margin."),
        build_prompt("The tests are done.", "peer"),
        build_attachment(type="queued_command", prompt="The tests are done.", origin={"kind": "peer"}),
        build_prompt("This session is being continued from a previous conversation.", isCompactSummary=True),
        {"type": "user", "message": None},
        build_prompt("Stop rewriting pushed commits."),
    )
    write_transcript(tmp_path, os.path.realpath(tmp_path / "fleet") + "/briefings", build_prompt("The ship checkout, at api. Its reports today: refunds are in."))
    write_transcript(tmp_path, os.path.realpath(tmp_path / "temp") + "/trial/api", build_prompt("Answer the picker with option A."))
    assert extract_messages(tmp_path) == ["Stop rewriting pushed commits."]


def test_academy_measures_a_review_until_you_type_again(tmp_path):
    def use_tool(second, name, **given):
        return {"type": "assistant", "timestamp": f"2026-12-20T10:{second // 60:02}:{second % 60:02}.000Z", "message": {"content": [{"type": "tool_use", "name": name, "input": given}]}}

    session = tmp_path / "0a1b2c3d-session.jsonl"
    session.write_text("".join(json.dumps(record) + "\n" for record in (
        use_tool(0, "Bash"), use_tool(60, "Skill", skill="review"), use_tool(90, "Agent"), build_prompt("<task-notification>done</task-notification>"),
        use_tool(240, "Bash"), build_prompt("Raise the PR."), use_tool(900, "Bash"),
    )))
    run = subprocess.run([sys.executable, "-I", str(REPO / "skills/academy/measure.py"), str(session)], capture_output=True, text=True, timeout=30)
    assert [line.split() for line in run.stdout.splitlines()] == [
        ["==", "0a1b2c3d", "1", "runs"], ["2026-12-20T10:01", "review", "3.0", "min", "tools=", "3", "agents=", "1"],
    ]
