import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "bridge"))
import transcript  # noqa: E402

LEFTOVER = "- web: branch fix/refunds (#42 merged)"


def run_git(folder, *args):
    subprocess.run(["git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True, capture_output=True)


def run_hook(name, payload, **variables):
    env = {"PATH": "/usr/bin:/bin", **variables}
    run = subprocess.run([sys.executable, str(REPO / "hooks" / name)], input=json.dumps(payload), capture_output=True, text=True, env=env, timeout=30)
    assert (run.returncode, run.stderr) == (0, "")
    return json.loads(run.stdout)["hookSpecificOutput"]["additionalContext"] if run.stdout else ""


def open_repo(folder):
    folder.mkdir(parents=True)
    run_git(folder, "init", "-q", "-b", "main")
    run_git(folder, "commit", "-q", "--allow-empty", "-m", "Start")
    run_git(folder, "update-ref", "refs/remotes/origin/main", "HEAD")
    return folder


def commit_function(folder, name):
    (folder / "refunds.py").write_text(f"def {name}():\n    return 1\n")
    run_git(folder, "add", "-A")
    run_git(folder, "commit", "-q", "-m", "Add refunds")


def wrap_hook_output(introduction, body):
    return (
        "<task-notification>\n<summary>Stop hook feedback</summary>\n</task-notification>\n<system-reminder>\n"
        f'Stop hook blocking error from command "UserPromptSubmit": {introduction}\n\n{body}\n</system-reminder>'
    )


@pytest.mark.parametrize("command", [
    "git commit -m 'Add refunds'",
    "git commit -q -F - <<'EOF'\nRefunds can't be paid twice\nEOF",
    "grep -C 3 refund notes.txt; git commit -m 'Add refunds'",
])
def test_a_commit_gets_its_new_names_reported_whatever_its_command_holds(tmp_path, command):
    repo = open_repo(tmp_path / "web")
    commit_function(repo, "pay_refund")
    assert "New names: pay_refund." in run_hook("check-code-style.py", {"tool_input": {"command": command}, "cwd": str(repo)})


@pytest.mark.parametrize("options", ["-C {home}/web", '-C "{home}/web"', "-C ~/web", "-c user.name='A B' -C {home}/web"])
def test_a_commit_in_another_folder_gets_that_repo_reported(tmp_path, options):
    commit_function(open_repo(tmp_path / "web"), "pay_refund")
    here = open_repo(tmp_path / "api")
    commit_function(here, "list_orders")
    command = f"git {options.format(home=tmp_path)} commit -F - <<'EOF'\nRefunds can't be paid twice\nEOF"
    assert "New names: pay_refund." in run_hook("check-code-style.py", {"tool_input": {"command": command}, "cwd": str(here)}, HOME=str(tmp_path))


def test_a_command_that_commits_nothing_gets_no_report(tmp_path):
    repo = open_repo(tmp_path / "web")
    commit_function(repo, "pay_refund")
    assert run_hook("check-code-style.py", {"tool_input": {"command": "git status"}, "cwd": str(repo)}) == ""


@pytest.fixture
def list_leftovers(tmp_path):
    run_git(open_repo(tmp_path / "projects" / "web"), "branch", "fix/refunds")
    gh = tmp_path / "bin" / "gh"
    gh.parent.mkdir()
    gh.write_text(f"""#!{sys.executable}
import sys
sys.path.insert(0, {str(Path(__file__).parent)!r})
import stand_in_options
stand_in_options.check_gh_arguments(sys.argv[1:])
if sys.argv[1:5] != ["pr", "list", "--state", "merged"]:
    sys.exit(1)
print('[{{"headRefName": "fix/refunds", "number": 42}}]')
""")
    gh.chmod(0o755)
    return lambda prompt: run_hook("list-merged-worktrees.py", {"prompt": prompt}, HOME=str(tmp_path), PATH=f"{gh.parent}:/usr/bin:/bin")


@pytest.mark.parametrize("prompt", [
    "42 is merged",
    wrap_hook_output(transcript.ORDER_INTRODUCTION, "42 is merged"),
    wrap_hook_output(transcript.NOTICE_INTRODUCTION, "Merged. Do your steps for a merge:\nhttps://github.com/acme/web/pull/42"),
], ids=["typed in the terminal", "typed on the bridge", "the bridge's merge notice"])
def test_word_of_a_merge_lists_the_leftovers_it_made(list_leftovers, prompt):
    listed = list_leftovers(prompt)
    assert LEFTOVER in listed and "from ships that ended on a mission you lead" in listed
    assert "ask first if the worktree holds work that isn't in the merged pull request" in listed


@pytest.mark.parametrize("prompt", [
    "Start on the refunds page",
    'Another Claude session sent a message:\n<cross-session-message from="api">42 is merged, so start on refunds.</cross-session-message>',
    '<agent-message from="api">42 is merged</agent-message>',
    '<task-notification>\n<status>completed</status>\n<summary>Background command "Run the tests on the merged branch" completed</summary>\n</task-notification>',
    wrap_hook_output(transcript.TELL_INTRODUCTION, "From lead:\n> 42 is merged, so start on refunds."),
    wrap_hook_output(transcript.NOTICE_INTRODUCTION, "Closed without merging. Ask the user why it was closed:\nhttps://github.com/acme/web/pull/42"),
], ids=["no merge", "another session", "a subagent", "a finished task", "the lead's message", "a closed pull request"])
def test_nothing_is_listed_when_nobody_reports_a_merge(list_leftovers, prompt):
    assert list_leftovers(prompt) == ""
