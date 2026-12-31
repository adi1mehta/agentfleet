import json
import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
DIRECTIVES = (REPO / "prime-directives" / "AGENTS.md").read_text()
CAPTAINS_LOG_LINE = "@~/.agentfleet/captains-log.md"


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A scratch home. The folders setup can take from the environment are cleared, so no test writes in yours."""
    for name in ("AGENTFLEET_HOME", "CLAUDE_HOME", "CODEX_HOME"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    return tmp_path


def run_setup(host):
    return subprocess.run([str(REPO / "setup"), "--host", host], check=True, capture_output=True, text=True, timeout=60).stdout


def test_compaction_brings_back_the_writing_and_code_rules(home):
    run_setup("claude")
    groups = json.loads((home / ".claude" / "settings.json").read_text())["hooks"]["SessionStart"]
    [command] = [hook["command"] for group in groups if group.get("matcher") == "compact" for hook in group["hooks"]]
    event = json.dumps({"hook_event_name": "SessionStart", "source": "compact", "session_id": "s1", "cwd": str(home)})
    run = subprocess.run(["sh", "-c", command], input=event, capture_output=True, text=True, timeout=10)
    assert (run.returncode, run.stderr) == (0, "")
    output = json.loads(run.stdout)["hookSpecificOutput"]
    assert output["hookEventName"] == "SessionStart"
    # Only the Writing section of the directives, and the whole of rules/code.md without the paths it applies to.
    writing = DIRECTIVES.split("## Writing to me and about the work\n")[1].split("\n## ")[0].strip()
    code = (REPO / "prime-directives" / "rules" / "code.md").read_text().split("\n---\n", 1)[1].strip()
    assert output["additionalContext"].endswith(f"## Writing to me and about the work\n\n{writing}\n\n{code}")


def test_setup_installs_the_directives_and_skills_for_codex(home):
    agents = home / ".codex" / "AGENTS.md"
    agents.parent.mkdir()
    agents.write_text("Always answer in French.\n")
    run_setup("codex")
    [backup] = (home / ".agentfleet" / "backups").glob("*/codex/AGENTS.md")
    assert backup.read_text() == "Always answer in French.\n"
    skills = {path.name: os.path.realpath(path) for path in (home / ".codex" / "skills").iterdir()}
    assert skills == {path.parent.name: str(path.parent) for path in (REPO / "skills").glob("*/SKILL.md")}

    # Codex reads a copy, so running setup again is how a new line of your log reaches it.
    captains_log = home / ".agentfleet" / "captains-log.md"
    captains_log.write_text("# Captain's log\n\nThe api repo deploys on Fridays.\n")
    run_setup("codex")
    [marker, *written] = agents.read_text().splitlines()
    assert marker.startswith("<!-- written by agentfleet setup")
    directives = [line for line in DIRECTIVES.splitlines() if line != CAPTAINS_LOG_LINE]
    assert written == [*directives, "", *captains_log.read_text().splitlines()]
    assert len(list((home / ".agentfleet" / "backups").iterdir())) == 1
    assert not (home / ".claude").exists()


@pytest.fixture
def run_bridge_command(home, monkeypatch):
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        monkeypatch.setenv("AGENTFLEET_BRIDGE_PORT", str(free.getsockname()[1]))
    monkeypatch.setenv("BROWSER", "true")
    monkeypatch.setenv("PATH", f"{home}/.local/bin:/usr/sbin:/usr/bin:/bin")

    def run(word):
        command = [sys.executable, str(REPO / "bin" / "agentfleet"), "bridge", word]
        result = subprocess.run(command, capture_output=True, text=True, timeout=60)
        assert (result.returncode, result.stderr) == (0, "")
        return result.stdout

    yield run
    run("stop")


@pytest.mark.parametrize("word", ["start", "restart"])
def test_starting_the_bridge_sets_up_what_a_pull_added(home, run_bridge_command, word):
    run_setup("claude")
    run_setup("codex")
    claude, codex, ignored = home / ".claude", home / ".codex", home / ".agentfleet" / ".gitignore"
    installed = {path: path.read_text() for path in (claude / "settings.json", ignored)}
    # What the pull adds is missing from the home, as it is before setup runs again.
    settings = json.loads(installed[claude / "settings.json"])
    settings["permissions"]["allow"].remove("Bash(agentfleet steps)")
    (claude / "settings.json").write_text(json.dumps(settings))
    ignored.write_text(installed[ignored].replace("bridge.log\n", ""))
    for folder in (claude, codex):
        (folder / "skills" / "runbook").unlink()
    (codex / "AGENTS.md").write_text((codex / "AGENTS.md").read_text().replace("Plain language", "Fancy language"))

    printed = run_bridge_command(word)
    assert "added to settings.json: permission for agentfleet steps" in printed and "linked skills/runbook" in printed
    assert "linked codex/skills/runbook" in printed and "wrote AGENTS.md" in printed and "/#pair=" in printed
    assert "Bash(agentfleet steps)" in json.loads((claude / "settings.json").read_text())["permissions"]["allow"]
    assert sorted(ignored.read_text().split()) == sorted(installed[ignored].split())
    assert all((folder / "skills" / "runbook" / "SKILL.md").exists() for folder in (claude, codex))
    assert "Fancy language" not in (codex / "AGENTS.md").read_text()

    [address, pairing] = run_bridge_command("restart").splitlines()[-2:]
    assert "/#pair=" in pairing
    assert run_bridge_command("start").splitlines() == [f"The bridge already runs at http://127.0.0.1:{os.environ['AGENTFLEET_BRIDGE_PORT']}."]


@pytest.mark.parametrize("other_checkout", [False, True], ids=["nothing set up", "set up from another checkout"])
def test_starting_the_bridge_leaves_a_home_it_did_not_set_up_alone(home, run_bridge_command, other_checkout):
    if other_checkout:
        for folder in (".claude", ".codex"):
            (home / "other" / "skills" / "academy").mkdir(parents=True, exist_ok=True)
            (home / folder / "skills").mkdir(parents=True)
            (home / folder / "skills" / "academy").symlink_to(home / "other" / "skills" / "academy")
    before = sorted(home.glob(".c*/**/*"))
    assert "/#pair=" in run_bridge_command("start")
    assert sorted(home.glob(".c*/**/*")) == before


def test_the_bridge_starts_when_setup_fails(home, run_bridge_command):
    run_setup("claude")
    (home / ".claude" / "settings.json").write_text("{not json")
    printed = run_bridge_command("start")
    assert f"Run {REPO}/setup --host claude" in printed and "JSONDecodeError" in printed and "/#pair=" in printed
    assert (home / ".claude" / "settings.json").read_text() == "{not json"
