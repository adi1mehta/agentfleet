"""List each review or ship skill run in a session: start, minutes until the next user turn, tool calls, subagents."""
import json
import sys
from datetime import datetime

SKILLS = {"review", "code-review", "ship", "plan-eng-review", "autoplan"}


def parse_time(stamp):
    return datetime.fromisoformat(stamp.replace("Z", "+00:00"))


def is_typed_by_user(entry):
    content = entry.get("message", {}).get("content")
    if isinstance(content, list):
        if any(isinstance(p, dict) and p.get("type") == "tool_result" for p in content):
            return False
        content = " ".join(p.get("text", "") for p in content if isinstance(p, dict))
    return bool(content and content.strip()) and not content.startswith("<")


for path in sys.argv[1:]:
    runs, run = [], None
    for line in open(path, errors="ignore"):
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        if entry.get("isSidechain"):
            continue
        stamp = entry.get("timestamp")
        if entry.get("type") == "user" and not entry.get("isMeta") and run and is_typed_by_user(entry):
            runs.append(run)
            run = None
        if entry.get("type") != "assistant":
            continue
        for part in entry.get("message", {}).get("content") or []:
            if not isinstance(part, dict) or part.get("type") != "tool_use":
                continue
            if part["name"] == "Skill" and part["input"].get("skill") in SKILLS:
                if run:
                    runs.append(run)
                run = {"skill": part["input"]["skill"], "start": stamp, "end": stamp, "tools": 0, "agents": 0}
            if run:
                run["tools"] += 1
                run["agents"] += part["name"] in ("Agent", "Task")
        if run:
            run["end"] = stamp
    if run:
        runs.append(run)
    print(f"== {path.split('/')[-1][:8]}  {len(runs)} runs")
    for run in runs:
        minutes = (parse_time(run["end"]) - parse_time(run["start"])).total_seconds() / 60
        print(f"  {run['start'][:16]} {run['skill']:16} {minutes:6.1f} min  tools={run['tools']:4} agents={run['agents']:3}")
