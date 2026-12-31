import subprocess
from pathlib import Path

SETUP = Path(__file__).resolve().parent.parent / "setup"


def test_git_keeps_only_what_you_wrote_in_the_fleet_home(tmp_path):
    env = {"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"}
    subprocess.run([SETUP, "--host", "claude"], env=env, check=True, capture_output=True)
    fleet_home = tmp_path / ".agentfleet"
    for name in ("fleet.db", "fleet.db-wal", "fleet-log-errors.log", "bridge.log", "bridge.lock", "attachments/a.png", "prune-tests/verdicts.json"):
        (fleet_home / name).parent.mkdir(exist_ok=True)
        (fleet_home / name).write_text("")
    status = subprocess.run(["git", "-C", fleet_home, "status", "--short"], env=env, check=True, capture_output=True, text=True).stdout
    assert status.split() == ["??", ".gitignore", "??", "captains-log.md"]
