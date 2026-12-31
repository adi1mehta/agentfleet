"""Write each session's user-typed messages since a date to one text file per session."""
import argparse
import glob
import json
import os
import re
import sys
import tempfile
from datetime import datetime

# The skill runs through a link in ~/.claude/skills, so find the repo from the link's target.
sys.path.insert(0, os.path.join(os.path.realpath(__file__).split("/skills/academy/")[0], "bridge"))
import serve  # noqa: E402
import transcript  # noqa: E402


def compile_template(template):
    return re.compile("(.*?)".join(map(re.escape, re.split(r"\{\w+\}", template))), re.S)


USER_PROMPTS = [compile_template(template) for template in (serve.LEAD_PROMPT, serve.SHIP_PROMPT)]
SESSION_PROMPTS = [compile_template(template) for template in (serve.WORKER_PROMPT, serve.CHECK_ORDER, transcript.RESUME_PROMPT)]


def read_typed_message(record):
    """What you typed in the terminal or on the bridge, without what the bridge or another session wrote around or instead of it."""
    if record.get("type") not in ("user", "attachment") or record.get("isSidechain") or record.get("isCompactSummary"):
        return ""
    order = transcript.match_order(record)
    if order and order.group(1) in transcript.NOTICE_LABELS:
        return ""
    text = order.group(2) if order else transcript.read_prompt(record)
    if any(template.match(text) for template in SESSION_PROMPTS):
        return ""
    return next((found.group(1) for template in USER_PROMPTS if (found := template.match(text))), text)


parser = argparse.ArgumentParser()
parser.add_argument("--since", required=True, help="YYYY-MM-DD")
parser.add_argument("--out", required=True)
parser.add_argument("--project", help="only this repo, e.g. projects-web")
args = parser.parse_args()

cutoff = datetime.fromisoformat(args.since).timestamp()
root = os.path.expanduser("~/.claude/projects")
# Nobody types in these: the bridge writes its briefings with model calls from the first, and sessions run trials in the others.
briefings = os.path.join(os.environ.get("AGENTFLEET_HOME") or os.path.expanduser("~/.agentfleet"), "briefings")
skipped_folders = tuple(f"{os.path.realpath(folder)}/" for folder in (briefings, tempfile.gettempdir(), "/tmp"))
os.makedirs(args.out, exist_ok=True)
total = 0
for path in sorted(glob.glob(f"{root}/*/*.jsonl"), key=os.path.getmtime):
    if os.path.getmtime(path) < cutoff:
        continue
    messages = []
    for line in open(path, errors="ignore"):
        try:
            entry = json.loads(line)
            content = read_typed_message(entry)
        except (ValueError, AttributeError, KeyError, TypeError):  # Claude Code can change a record's shape.
            continue
        if not content or entry.get("timestamp", "") < args.since or f"{entry.get('cwd')}/".startswith(skipped_folders):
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
