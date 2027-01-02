"""The repos your gh account can reach, read from GitHub, and their clones on this Mac."""
import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import threading
import time
import traceback
from collections import defaultdict

import fleet_log

READ_SECONDS = 600
# A form that opens asks for a newer list than this, and sooner when the last read failed.
FRESH_SECONDS, RETRY_SECONDS = 30, 5
CLONE_SECONDS = 1800
# An ssh alias such as github.com-work is how one machine keeps two accounts apart.
GITHUB_REMOTE = re.compile(r"(?:^|[@/])(?:www\.|ssh\.)?github\.com(?:-[\w-]+)?(?::\d+)?[:/]([\w.-]+/[\w.-]+?)(?:\.git)?/?$", re.IGNORECASE)
CLONE_LOCKS = defaultdict(threading.Lock)


def read_github_repos():
    """Every repo the account can reach that isn't archived, or None and why: "missing", "signed out" or "no answer"."""
    try:
        result = subprocess.run(
            ["gh", "api", "--paginate", "--slurp", "user/repos?per_page=100"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120,
        )
        if result.returncode == 0:
            return [(repo["full_name"], repo["pushed_at"]) for page in json.loads(result.stdout) for repo in page if not repo["archived"]], None
    except FileNotFoundError:
        return None, "missing"
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired):
        return None, "no answer"
    return None, "signed out" if result.returncode == 4 or "HTTP 401" in result.stderr else "no answer"


def read_clone_repo(folder):
    """The owner/name a clone's remote has on GitHub, its origin's before any other's, or None."""
    try:
        listed = subprocess.run(["git", "-C", folder, "remote", "-v"], capture_output=True, text=True, timeout=20).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    remotes = [line.split() for line in listed.splitlines() if line.endswith("(fetch)")]
    found = {name: match[1] for name, url, *_ in remotes if (match := GITHUB_REMOTE.search(url))}
    return found.get("origin") or next(iter(found.values()), None)


def find_clone_folders(db):
    """The repo folders sessions ran in, the clones beside them and those in the clone folder you saved, each with when its git settings last changed."""
    folders = set(fleet_log.list_used_folders(db))
    parents = {os.path.dirname(folder) for folder in folders | fleet_log.list_clones(db).keys()}
    for parent in parents | set(filter(None, [fleet_log.read_saved_folder(db)])):
        try:
            folders |= {entry.path for entry in os.scandir(parent) if os.path.isdir(os.path.join(entry.path, ".git"))}
        except OSError:
            continue
    changed = {}
    for folder in folders:
        git = os.path.join(folder, ".git")
        settings = os.path.join(git, "config")
        try:
            changed[folder] = os.stat(settings if os.path.exists(settings) else git).st_mtime
        except OSError:
            continue
    return changed


def refresh_clones(db):
    known, changed = fleet_log.list_clones(db), find_clone_folders(db)
    # git runs with no transaction open, and only for a folder whose settings changed.
    read = [(folder, read_clone_repo(folder), at) for folder, at in changed.items() if folder not in known or known[folder]["changed_at"] != at]
    gone = known.keys() - changed.keys()
    if read or gone:
        with db:
            fleet_log.save_clones(db, read, gone)


class RepoReader:
    """Keeps the log's copy of GitHub's list current: every ten minutes, and when a form asks."""

    def __init__(self):
        self.wake, self.reading, self.next_read = threading.Event(), True, 0

    def ask_read(self):
        if not self.reading and time.time() > self.next_read:
            self.reading = True
            self.wake.set()

    def read_forever(self):
        while True:
            self.reading, problem = True, "no answer"
            self.wake.clear()
            try:
                repos, problem = read_github_repos()
                db = fleet_log.open_log()
                with db:
                    fleet_log.save_github_repos(db, repos, problem)
                db.close()
            except Exception:
                traceback.print_exc()
            self.next_read, self.reading = time.time() + (RETRY_SECONDS if problem else FRESH_SECONDS), False
            self.wake.wait(READ_SECONDS)


def clone_repo(repo, folder):
    """Clone a repo from GitHub into a folder that doesn't exist yet; return why not, or None."""
    with CLONE_LOCKS[folder]:
        if os.path.lexists(folder):
            if fleet_log.check_repo_folder(folder) and (read_clone_repo(folder) or "").lower() == repo.lower():
                return None
            return f"{folder} already exists and isn't a clone of {repo}. Move it away, then try again."
        parent, staging = os.path.dirname(folder), None
        try:
            os.makedirs(parent, exist_ok=True)
            # Cloned beside its place and moved there whole, so a clone cut off never looks like a finished one.
            staging = tempfile.mkdtemp(prefix=".agentfleet-clone-", dir=parent)
            cloned = os.path.join(staging, os.path.basename(folder))
            result = subprocess.run(
                ["gh", "repo", "clone", repo, cloned], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=CLONE_SECONDS,
                env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
            )
            if result.returncode:
                lines = [line for line in result.stderr.strip().splitlines() if not line.startswith("Cloning into")]
                return f"Couldn't clone {repo} to {folder}: " + ("\n".join(lines)[-1000:] or f"gh exited with {result.returncode}")
            if os.path.lexists(folder):
                return f"{folder} already exists now, so the new clone of {repo} was dropped. Move it away, then try again."
            os.rename(cloned, folder)
        except (OSError, subprocess.TimeoutExpired) as failure:
            return f"Couldn't clone {repo} to {folder}: {failure}"
        finally:
            if staging:
                shutil.rmtree(staging, ignore_errors=True)
    return None


def clone_missing_repos(kind, start_id):
    """Clone what a start needs that isn't on this Mac; return why one failed, or None."""
    db = fleet_log.open_log()
    try:
        for clone in fleet_log.list_start_clones(db, kind, start_id):
            if error := clone_repo(clone["repo"], clone["folder"]):
                return error
            # Saved at once: the next check looks only in folders sessions ran in and beside the clones it knows.
            with db:
                fleet_log.save_clones(db, [(clone["folder"], clone["repo"], 0)])
    finally:
        db.close()
    return None


def explain_start_error(error, folder, button):
    """Claude Code's reason, with the command that settles it when the folder was never opened there."""
    if "Workspace not trusted" not in error:
        return error
    return f"{error}\nRun this in a terminal, answer \"Yes, I trust this folder\", exit, then press {button} here:\ncd {shlex.quote(folder)} && claude"
