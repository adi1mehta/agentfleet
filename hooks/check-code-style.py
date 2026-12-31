#!/usr/bin/env python3
"""After a git commit, report the branch's comment ratio and new names (functions, classes, constants, fields) against rules/code.md."""
import json
import os
import re
import subprocess
import sys

CODE_SUFFIXES = (".py", ".ts", ".tsx", ".js", ".jsx", ".sh")
SKIPPED_PATHS = re.compile(r"(/migrations/|/components/ui/|\.lock$|lock\.json$|\.min\.js$)")
PY_NAME = re.compile(r"^\s*(?:async\s+)?(?:def|class)\s+(\w+)")
PY_FIELD = re.compile(
    r"^(?:(?!__)(\w+)\s*(?::[^=]+)?=(?!=)"
    r"|    (?!__)(\w+)\s*:\s*[^=\s]"
    r"|    ([A-Z][A-Z0-9_]+)\s*="
    r"|    (\w+)\s*=\s*(?:models\.\w+|Column|mapped_column|Field|relationship)\()"
)
JS_NAME = re.compile(
    r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?"
    r"(?:function\s+(\w+)|class\s+(\w+)|(?:const|let)\s+(\w+)\s*=\s*(?:async\s*)?(?:\(|function)"
    r"|const\s+([A-Z][A-Z0-9_]+)\s*=|(?:interface|type|enum)\s+(\w+))"
)
COMMIT_FOLDER = re.compile(
    r"""\bgit[ \t]+(?:-c[ \t]+(?:'[^']*'|"[^"]*"|[^\s'"])+[ \t]+)*-C[ \t]+(?:"([^"]+)"|'([^']+)'|([^\s;&|]+))[^|;&\n]*\bcommit\b"""
)
RATIO_LIMIT = 0.15
NAMES_SHOWN = 30


def run_git(repo, *args):
    result = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, timeout=20)
    return result.stdout if result.returncode == 0 else ""


def find_repo(payload):
    folder = COMMIT_FOLDER.search(payload["tool_input"]["command"])
    return os.path.expanduser(next(filter(None, folder.groups()))) if folder else payload.get("cwd") or "."


def find_merge_base(repo):
    for base in ("origin/develop", "origin/main", "origin/master"):
        merge_base = run_git(repo, "merge-base", "HEAD", base).strip()
        if merge_base:
            return base, merge_base
    return None, None


def count_added_lines(diff):
    code = comments = 0
    names, path, in_docstring = [], "", False
    for line in diff.splitlines():
        if line.startswith("+++ "):
            path, in_docstring = line[6:] if line.startswith("+++ b/") else "", False
            continue
        if not line.startswith("+") or not path.endswith(CODE_SUFFIXES) or SKIPPED_PATHS.search(path):
            continue
        text = line[1:].strip()
        if not text:
            continue
        if path.endswith(".py"):
            quotes = text.count('"""') + text.count("'''")
            is_comment = in_docstring or quotes > 0 or text.startswith("#")
            if quotes % 2 == 1:
                in_docstring = not in_docstring
            match = PY_NAME.match(line[1:]) or PY_FIELD.match(line[1:])
        else:
            is_comment = text.startswith(("//", "/*", "*", "#!")) or (path.endswith(".sh") and text.startswith("#"))
            match = JS_NAME.match(line[1:])
        if is_comment:
            comments += 1
        else:
            code += 1
        if match and not is_comment:
            names.append(next(group for group in match.groups() if group))
    return code, comments, names


def main():
    payload = json.load(sys.stdin)
    command = payload.get("tool_input", {}).get("command", "")
    if not re.search(r"\bgit\b[^|;&]*\bcommit\b", command):
        return
    repo = find_repo(payload)
    base, merge_base = find_merge_base(repo)
    if not merge_base:
        return
    code, comments, names = count_added_lines(run_git(repo, "diff", "--unified=0", f"{merge_base}..HEAD"))
    if code == 0:
        return
    ratio = comments / code
    lines = [
        f"Style check on this branch vs {base} (rules in ~/.claude/rules/code.md; read it now if you haven't this session):",
        f"- Comment and docstring lines: {comments} for {code} added code lines ({ratio:.0%}; the guide is under 15%)."
        + (" Over the guide: cut comments that restate the code before review." if ratio >= RATIO_LIMIT else ""),
    ]
    if names:
        unique = list(dict.fromkeys(names))
        shown = ", ".join(unique[:NAMES_SHOWN]) + (f" and {len(unique) - NAMES_SHOWN} more" if len(unique) > NAMES_SHOWN else "")
        lines.append(
            f"- New names: {shown}. Each must be a verb and a noun saying what it does, no sentence names, "
            "and match what it does. Rename any that fail before review."
        )
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": "\n".join(lines)}}))


if __name__ == "__main__":
    try:
        main()
    except Exception:  # a broken check must never block a commit
        pass
