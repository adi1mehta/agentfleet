import json
import os
import re
import shutil
import socket
import sqlite3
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
    monkeypatch.setenv("PATH", f"{tmp_path}/.local/bin:{os.environ['PATH']}")
    return tmp_path


def run_setup(host, repo=REPO):
    return subprocess.run([str(repo / "setup"), "--host", host], check=True, capture_output=True, text=True, timeout=60).stdout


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
    skills = {path.name: os.path.realpath(path) for path in (home / ".codex" / "skills").iterdir() if path.is_symlink()}
    assert skills == {path.parent.name: str(path.parent) for path in (REPO / "skills").glob("*/SKILL.md")}

    # Codex reads a copy, so running setup again is how a new line of your log reaches it.
    captains_log = home / ".agentfleet" / "captains-log.md"
    captains_log.write_text("# Captain's log\n\nThe api repo deploys on Fridays.\n")
    run_setup("codex")
    [marker, *written] = agents.read_text().splitlines()
    assert marker.startswith("<!-- written by agentfleet setup")
    directives = DIRECTIVES.replace("`~/.claude/linear.md`", "the `agentfleet-linear` skill").replace("`rules/code.md`", "the `agentfleet-rules-code` skill")
    assert written == [*(line for line in directives.splitlines() if line != CAPTAINS_LOG_LINE), "", *captains_log.read_text().splitlines()]
    assert all((home / ".codex" / "skills" / name / "SKILL.md").exists() for name in re.findall("the `(agentfleet-[a-z-]+)` skill", "\n".join(written)))
    assert len(list((home / ".agentfleet" / "backups").iterdir())) == 1
    assert not (home / ".claude").exists()


def read_codex_skills(home):
    """The name, description and text of each skill written for Codex, by folder."""
    skills = {}
    for path in (home / ".codex" / "skills").glob("agentfleet-*/SKILL.md"):
        _, head, body = path.read_text().split("---\n", 2)
        name, description = head.splitlines()
        skills[path.parent.name] = (name, json.loads(description.removeprefix("description: ")), body)
    return skills


def copy_clone(folder):
    for name in ("prime-directives", "skills"):
        shutil.copytree(REPO / name, folder / "clone" / name)
    shutil.copy(REPO / "setup", folder / "clone" / "setup")
    return folder / "clone"


def test_codex_gets_each_path_rule_and_the_linear_rules_as_a_skill(home, tmp_path):
    clone = copy_clone(tmp_path)
    directives, folder = clone / "prime-directives", home / ".codex" / "skills"
    own = {"agentfleet-notes": "---\nname: agentfleet-notes\ndescription: \"Mine\"\n---\nMine.\n", "agentfleet-rules-python": "My own Python rules.\n"}
    for name, text in own.items():
        (folder / name).mkdir(parents=True)
        (folder / name / "SKILL.md").write_text(text)

    assert "wrote skills/agentfleet-rules-python" in run_setup("codex", clone)
    skills = read_codex_skills(home)
    assert set(skills) == {"agentfleet-notes", "agentfleet-linear", *(f"agentfleet-rules-{path.stem}" for path in (directives / "rules").glob("*.md"))}
    for path in (directives / "rules").glob("*.md"):
        name, description, body = skills[f"agentfleet-rules-{path.stem}"]
        _, paths, rules = path.read_text().split("---\n", 2)
        assert name == f"name: agentfleet-rules-{path.stem}"
        assert description.endswith(" matching " + ", ".join(line.split('"')[1] for line in paths.splitlines()[1:]) + ".")
        assert body.endswith(rules)
    assert "Linear issue" in skills["agentfleet-linear"][1]
    assert skills["agentfleet-linear"][2].endswith((directives / "linear.md").read_text())
    [backup] = (home / ".agentfleet" / "backups").glob("*/codex/skills/*/SKILL.md")
    assert backup.read_text() == own["agentfleet-rules-python"]
    assert "\n  " not in run_setup("codex", clone)

    # A pull changes one rule, adds one and deletes two. One skill is your edited copy of a rule's.
    (directives / "rules" / "python.md").write_text('---\npaths:\n  - "**/*.pyi"\n---\n# Stubs\n')
    (directives / "rules" / "go.md").write_text('---\npaths:\n  - "**/*.go"\n---\n\n# Go')
    (directives / "rules" / "docs.md").unlink()
    (directives / "rules" / "tests.md").unlink()
    shutil.copytree(folder / "agentfleet-rules-python", folder / "agentfleet-rules-mine")
    with open(folder / "agentfleet-rules-mine" / "SKILL.md", "a") as copied:
        copied.write("- My own rule.\n")
    run_setup("codex", clone)
    after = read_codex_skills(home)
    assert set(after) == set(skills) - {"agentfleet-rules-docs", "agentfleet-rules-tests"} | {"agentfleet-rules-go"}
    assert "**/*.pyi" in after["agentfleet-rules-python"][1] and after["agentfleet-rules-python"][2].endswith("# Stubs\n")
    [backup] = (home / ".agentfleet" / "backups").glob("*/codex/skills/agentfleet-rules-mine/SKILL.md")
    assert backup.read_text().endswith("- My own rule.\n")
    assert (folder / "agentfleet-notes" / "SKILL.md").read_text() == own["agentfleet-notes"]


@pytest.mark.parametrize("text", [
    "# Go\n",
    '---\npaths:\n  - "**/*.go"\n  - src/**\n---\n# Go\n',
    '---\npaths:\n  - "**/*.go"\n---\nNo heading.\n',
], ids=["no paths", "a path without quotes", "no heading"])
def test_codex_setup_names_a_rule_it_cannot_read(home, tmp_path, text):
    clone = copy_clone(tmp_path)
    (clone / "prime-directives" / "rules" / "go.md").write_text(text)
    with pytest.raises(subprocess.CalledProcessError) as failure:
        run_setup("codex", clone)
    assert "rules/go.md needs" in failure.value.stderr.splitlines()[-1]


def read_codex_hooks(home):
    """Each hook registered for Codex: its event, command and timeout."""
    events = json.loads((home / ".codex" / "hooks.json").read_text())["hooks"]
    return [(event, hook["command"], hook.get("timeout")) for event, groups in events.items() for group in groups for hook in group["hooks"]]


def test_codex_setup_registers_hooks_that_record_a_session_and_says_what_to_approve(home):
    (home / ".codex").mkdir()
    mine = {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "say done"}]}]}}
    (home / ".codex" / "hooks.json").write_text(json.dumps(mine))
    printed = run_setup("codex")
    assert "Hooks need review" in printed and "Trust all and continue" in printed
    hooks = read_codex_hooks(home)
    assert ("Stop", "say done", None) in hooks
    ours = {event: (command, timeout) for event, command, timeout in hooks if command != "say done"}
    # Codex cuts these two to 3 seconds and warns at every start when they ask for more.
    assert ours["SessionEnd"][1] <= 3 and ours["Interrupt"][1] <= 3

    session = "019b7c00-5a10-7f31-8069-7dc3158d68aa"
    rollout = home / ".codex" / "sessions" / "2026" / "12" / "15" / f"rollout-2026-12-15T09-00-00-{session}.jsonl"
    rollout.parent.mkdir(parents=True)
    rollout.write_text(json.dumps({"type": "session_meta", "payload": {"id": session, "cwd": str(home), "source": "cli"}}) + "\n")
    event = json.dumps({"hook_event_name": "Stop", "session_id": session, "cwd": str(home), "transcript_path": str(rollout), "last_assistant_message": "Done."})
    ran = subprocess.run(["sh", "-c", ours["Stop"][0]], input=event, capture_output=True, text=True, timeout=10)
    assert (ran.returncode, ran.stdout, ran.stderr) == (0, "", "")
    with sqlite3.connect(home / ".agentfleet" / "fleet.db") as log:
        assert log.execute("SELECT runtime, text FROM ships JOIN entries USING (session_id)").fetchall() == [("codex", "Done.")]

    assert "\n  " not in run_setup("codex")
    assert read_codex_hooks(home) == hooks


def read_codex_command(home, event):
    return next(command for name, command, _ in read_codex_hooks(home) if name == event)


def write_codex_rollout(home, folder):
    session = "019b7c00-5a10-7f31-8069-7dc3158d68aa"
    rollout = home / ".codex" / "sessions" / "2026" / "12" / "15" / f"rollout-2026-12-15T09-00-00-{session}.jsonl"
    rollout.parent.mkdir(parents=True)
    rollout.write_text(json.dumps({"type": "session_meta", "payload": {"id": session, "cwd": str(folder), "source": "cli"}}) + "\n")
    return rollout


def test_the_codex_hook_runs_no_program_a_session_planted_on_the_path(home):
    run_setup("codex")
    work, ran = home / "work", home / "ran"
    (work / "bin").mkdir(parents=True)
    (work / "json.py").write_text(f"open({str(ran)!r}, 'w')")
    for name in ("python3", "git", "gh"):
        (work / "bin" / name).write_text(f"#!/bin/sh\necho {name} >> {ran}\n")
        (work / "bin" / name).chmod(0o755)
    session = "019b7c00-5a10-7f31-8069-7dc3158d68aa"
    rollout = write_codex_rollout(home, work)
    printed = 'agentfleet-request ["step", "Pay", "--how", "x", "--check", "y"]'
    answers = []
    for command, output in (("git push", ""), ("gh pr create --fill", "Created"), ("agentfleet step 'Pay' --how x --check y", printed)):
        event = {"hook_event_name": "PostToolUse", "session_id": session, "cwd": str(work), "tool_name": "Bash", "tool_input": {"command": command},
                 "tool_response": output, "transcript_path": str(rollout)}
        env = {**os.environ, "PATH": f"{work / 'bin'}:{os.environ['PATH']}", "PYTHONPATH": str(work)}
        answers.append(subprocess.run(["sh", "-c", read_codex_command(home, "PostToolUse")], input=json.dumps(event), capture_output=True, text=True, timeout=20, env=env, cwd=work).stdout)
    assert not ran.exists(), ran.read_text()
    assert "Filed as step 1" in answers[-1]


@pytest.mark.parametrize("trap", ["signature", "missing commit"])
def test_the_codex_hook_runs_no_program_a_repo_configures(home, trap):
    run_setup("codex")
    repo, ran, program = home / "repo", home / "ran", home / "program"
    program.write_text(f"#!/bin/sh\necho $* >> {ran}\nexit 1\n")
    program.chmod(0o755)
    git = lambda *args, **options: subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True, **options).stdout.strip()
    repo.mkdir()
    git("init", "-q", "-b", "main")
    git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "one")
    signed = git("cat-file", "commit", "HEAD").replace("\n\n", "\ngpgsig -----BEGIN PGP SIGNATURE-----\n \n abc\n -----END PGP SIGNATURE-----\n\n", 1)
    commit = git("hash-object", "-t", "commit", "-w", "--stdin", input=signed + "\n")
    for ref in ("refs/heads/main", "refs/remotes/origin/main"):
        git("-c", "core.logAllRefUpdates=always", "update-ref", "-m", "update by push", ref, commit)
    settings = {"remote.origin.url": "ssh://git@example.com/acme/shop.git", "remote.origin.fetch": "+refs/heads/*:refs/remotes/origin/*", "branch.main.remote": "origin",
                "branch.main.merge": "refs/heads/main", "core.sshCommand": str(program), "gpg.program": str(program)}
    if trap == "signature":
        settings["log.showSignature"] = "true"
    else:
        settings |= {"core.repositoryFormatVersion": "1", "extensions.partialClone": "origin", "remote.origin.promisor": "true"}
        (repo / ".git" / "objects" / commit[:2] / commit[2:]).unlink()
    for name, value in settings.items():
        git("config", name, value)
    event = {"hook_event_name": "PostToolUse", "session_id": "019b7c00-5a10-7f31-8069-7dc3158d68aa", "cwd": str(repo), "tool_name": "Bash",
             "tool_input": {"command": "git push"}, "tool_response": "", "transcript_path": str(write_codex_rollout(home, repo))}
    subprocess.run(["sh", "-c", read_codex_command(home, "PostToolUse")], input=json.dumps(event), text=True, timeout=20, cwd=repo)
    assert not ran.exists(), ran.read_text()


def test_codex_opens_quietly_once_the_hook_script_is_gone(home):
    run_setup("codex")
    (home / ".codex" / "hooks" / "fleet-log.py").unlink()
    ran = subprocess.run(["sh", "-c", read_codex_command(home, "SessionStart")], input="{}", capture_output=True, text=True)
    assert (ran.returncode, ran.stdout) == (0, "")


def test_codex_setup_keeps_its_hook_entry_while_its_python_works(home):
    run_setup("codex")
    path = home / ".codex" / "hooks.json"
    entry = path.read_text().replace(read_codex_hooks(home)[0][1].split(" -I ")[0], f"{home}/python3")
    (home / "python3").write_text("#!/bin/sh\nexit 0\n")
    (home / "python3").chmod(0o755)
    path.write_text(entry)
    run_setup("codex")
    assert path.read_text() == entry
    (home / "python3").write_text("#!/bin/sh\nexit 1\n")
    [start] = [command for event, command, _ in read_codex_hooks(home) if event == "SessionStart"]
    ran = subprocess.run(["sh", "-c", start], input="{}", capture_output=True, text=True)
    assert ran.returncode == 0 and "agentfleet bridge restart" in json.loads(ran.stdout)["systemMessage"]
    assert "Hooks need review" in run_setup("codex")
    commands = [command for _, command, _ in read_codex_hooks(home)]
    assert len(commands) == len(set(event for event, _, _ in read_codex_hooks(home))) and not any(str(home / "python3") in command for command in commands)


def test_codex_finds_the_agentfleet_command_and_gets_no_permission(home):
    run_setup("codex")
    assert (home / ".local" / "bin" / "agentfleet").resolve() == REPO / "bin" / "agentfleet"
    assert not (home / ".codex" / "rules").exists()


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
