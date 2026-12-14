#!/usr/bin/env python3
"""After a compaction, put the Writing section and rules/code.md back in front of Claude."""
import json
import os
import re

CLAUDE_HOME = os.path.expanduser("~/.claude")


def read_section(path, heading):
    text = open(path).read()
    match = re.search(rf"^## {re.escape(heading)}\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    return match.group(1).strip() if match else ""


def read_rules(path):
    return re.sub(r"\A---\n.*?\n---\n", "", open(path).read(), flags=re.S).strip()


def main():
    writing = read_section(os.path.join(CLAUDE_HOME, "CLAUDE.md"), "Writing to me and about the work")
    code = read_rules(os.path.join(CLAUDE_HOME, "rules", "code.md"))
    context = (
        "The conversation was just compacted. These guidelines from ~/.claude apply to every "
        "message and change from here on.\n\n## Writing to me and about the work\n\n"
        f"{writing}\n\n{code}"
    )
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": context}}))


if __name__ == "__main__":
    try:
        main()
    except Exception:  # a missing file must never block the session
        pass
