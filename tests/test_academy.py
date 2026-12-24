import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

EXTRACT = Path(__file__).resolve().parent.parent / "skills" / "academy" / "extract.py"


def write_transcript(home, folder, cwd, entrypoint, text):
    path = home / ".claude" / "projects" / folder / "0a1b2c3d-session.jsonl"
    path.parent.mkdir(parents=True)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    path.write_text(json.dumps({"type": "user", "message": {"role": "user", "content": text}, "timestamp": now, "cwd": cwd, "entrypoint": entrypoint}) + "\n")


def test_academy_reads_what_you_typed_and_skips_the_bridges_briefings(tmp_path):
    fleet_home = tmp_path / "fleet"
    briefings = os.path.realpath(fleet_home) + "/briefings"
    write_transcript(tmp_path, "-work-projects-api", "/work/projects/api", "cli", "Stop rewriting pushed commits.")
    write_transcript(tmp_path, briefings.replace("/", "-"), briefings, "sdk-cli", "The ship checkout, at api. Its reports today: refunds are in.")
    since = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
    out = tmp_path / "out"
    env = {**os.environ, "HOME": str(tmp_path), "AGENTFLEET_HOME": str(fleet_home)}
    run = subprocess.run([sys.executable, str(EXTRACT), "--since", since, "--out", str(out)], capture_output=True, text=True, env=env, timeout=30)
    assert run.returncode == 0, run.stderr
    assert [path.read_text().split("\n", 1)[1] for path in out.iterdir()] == ["Stop rewriting pushed commits.\n\n"]
