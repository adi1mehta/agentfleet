"""Write each session's user-typed messages since a date to one text file per session."""
import argparse
import glob
import json
import os
import re
from datetime import datetime

COMMAND = re.compile(r"<command-name>(/[^<]+)</command-name>(?:\s*<command-args>([^<]*)</command-args>)?")
SKIP = re.compile(r"^(<command-message|<local-command|<system-reminder|Caveat:|\[Request interrupted|<task-notification|<bash-|<agent-message)")

parser = argparse.ArgumentParser()
parser.add_argument("--since", required=True, help="YYYY-MM-DD")
parser.add_argument("--out", required=True)
parser.add_argument("--project", help="only this repo, e.g. projects-web")
args = parser.parse_args()

cutoff = datetime.fromisoformat(args.since).timestamp()
root = os.path.expanduser("~/.claude/projects")
# The bridge writes its briefings with model calls from here: their prompts are agents' reports, not what you typed.
briefings = os.path.realpath(os.path.join(os.environ.get("AGENTFLEET_HOME") or os.path.expanduser("~/.agentfleet"), "briefings"))
os.makedirs(args.out, exist_ok=True)
total = 0
for path in sorted(glob.glob(f"{root}/*/*.jsonl"), key=os.path.getmtime):
    if os.path.getmtime(path) < cutoff:
        continue
    messages = []
    for line in open(path, errors="ignore"):
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        if entry.get("type") != "user" or entry.get("isMeta") or entry.get("isSidechain") or f"{entry.get('cwd')}/".startswith(f"{briefings}/"):
            continue
        content = entry.get("message", {}).get("content")
        if isinstance(content, list):
            content = "\n".join(p.get("text", "") for p in content if isinstance(p, dict) and p.get("type") == "text")
        if not isinstance(content, str):
            continue
        content = content.strip()
        command = COMMAND.search(content)
        if command:
            content = f"[ran {command.group(1)}] {command.group(2) or ''}".strip()
        if not content or SKIP.match(content) or "session is being continued from a previous conversation" in content:
            continue
        if entry.get("timestamp", "") < args.since:
            continue
        messages.append((entry.get("timestamp", "")[:16], content[:3000]))
    folder = os.path.basename(os.path.dirname(path))
    project = re.sub(r"--claude-worktrees-.*$", "", re.sub(r"^-Users-[^-]+-", "", folder))
    if not messages or (args.project and project != args.project):
        continue
    total += len(messages)
    with open(os.path.join(args.out, f"{project}__{os.path.basename(path)[:8]}.txt"), "w") as out:
        for timestamp, content in messages:
            out.write(f"--- {timestamp}\n{content}\n\n")
print(f"{total} messages")
