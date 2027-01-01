#!/usr/bin/env python3
"""When you or the bridge says "merged", list local worktrees and branches whose pull request has merged."""
import glob
import json
import os
import re
import subprocess
import sys

# Hooks run through links in ~/.claude/hooks, so find the repo from the link's target.
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "bridge"))
import transcript  # noqa: E402

REPO_GLOBS = ("~/projects/*", "~/projects/*/main")
EXTRA_GLOBS_FILE = "~/.agentfleet/repo-globs"
KEPT_BRANCHES = {"develop", "main", "master"}


def run(args, cwd):
    result = subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=20)
    return result.stdout if result.returncode == 0 else ""


def read_repo_globs():
    path = os.path.expanduser(EXTRA_GLOBS_FILE)
    extra = open(path).read().split() if os.path.exists(path) else []
    return (*REPO_GLOBS, *extra)


def find_repos():
    for pattern in read_repo_globs():
        for path in sorted(glob.glob(os.path.expanduser(pattern))):
            if os.path.isdir(os.path.join(path, ".git")):
                yield path


def list_worktrees(repo):
    worktrees, path = {}, None
    for line in run(["git", "worktree", "list", "--porcelain"], repo).splitlines():
        if line.startswith("worktree "):
            path = line[len("worktree "):]
        elif line.startswith("branch ") and path != repo:
            worktrees[line[len("branch refs/heads/"):]] = path
    return worktrees


def name_repo(repo):
    return os.path.basename(os.path.dirname(repo) if repo.endswith("/main") else repo)


def find_leftovers(repo):
    worktrees = list_worktrees(repo)
    branches = set(run(["git", "for-each-ref", "refs/heads", "--format=%(refname:short)"], repo).split()) - KEPT_BRANCHES
    if not branches:
        return []
    merged = run(["gh", "pr", "list", "--state", "merged", "--limit", "100", "--json", "headRefName,number"], repo)
    merged_heads = {pr["headRefName"]: pr["number"] for pr in json.loads(merged or "[]")}
    leftovers = []
    for branch in sorted(branches & merged_heads.keys()):
        where = f"worktree {os.path.relpath(worktrees[branch], repo)}, " if branch in worktrees else ""
        leftovers.append(f"{where}branch {branch} (#{merged_heads[branch]} merged)")
    return leftovers


def check_merge_reported(prompt):
    if transcript.WAKING_PROMPT.match(prompt):
        order = transcript.ORDER.fullmatch(prompt)
        prompt = order.group(2) if order and order.group(1) in (transcript.ORDER_INTRODUCTION, transcript.NOTICE_INTRODUCTION) else ""
    return re.search(r"\bmerged\b", prompt, re.IGNORECASE)


def main():
    if not check_merge_reported(json.load(sys.stdin).get("prompt", "")):
        return
    report = []
    for repo in find_repos():
        for leftover in find_leftovers(repo):
            report.append(f"- {name_repo(repo)}: {leftover}")
    if not report:
        return
    context = (
        "Local leftovers whose pull request has merged. Remove the ones from your work, and from ships that ended on a mission you lead, "
        "this turn (worktree, then branch, then its test databases); ask first if the worktree holds work that isn't in the merged pull request, "
        "another open pull request uses it, or a running process holds its lock, and before removing any other session's:\n" + "\n".join(report)
    )
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": context}}))


if __name__ == "__main__":
    try:
        main()
    except Exception:  # a failed lookup must never block the prompt
        pass
