import json
import os
import subprocess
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
    assert skills == {name: str(REPO / "skills" / name) for name in ("academy", "prune-tests", "runbook")}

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
