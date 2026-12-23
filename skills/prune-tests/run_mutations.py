#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["coverage", "pyflakes"]
# ///
"""Break code one edit at a time and record which tests notice. SKILL.md describes the files.

Usage: run_mutations.py start|wait|status|stop|clean <queue folder> [group]
"""
import ast
import difflib
import fcntl
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
import xml.etree.ElementTree as ElementTree
from contextlib import contextmanager, suppress
from pathlib import Path

import coverage
from pyflakes import checker, messages

SLOTS = Path.home() / ".cache" / "prune-tests"
CRASH = re.compile(r"(NameError|UnboundLocalError|ImportError|ModuleNotFoundError|SyntaxError|IndentationError)\b")
DEFAULTS = {
    "workers": 5, "runner": "pytest", "folder": ".", "setup": None, "env": {}, "coverage": None,
    "flow_tests": [], "ignore_tests": [], "time_limit_seconds": 300,
}


STOPPING = threading.Event()


class InvalidBreak(Exception):
    pass


def load_settings(queue):
    return {**DEFAULTS, **json.loads((queue / "queue.json").read_text())}


def read_results(path):
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def read_breaks(path):
    """Subagents write these by hand, so a bad line becomes a break that reports its problem."""
    *lines, last = path.read_text().split("\n")
    entries = []
    for number, line in enumerate([*lines, last], 1):
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
            if not isinstance(entry, dict):
                raise ValueError("not an object")
        except ValueError as error:
            if number > len(lines):
                # No newline yet: still being written.
                continue
            entry = {"problem": f"line {number} is not valid JSON: {error}"}
        missing = [key for key in ("path", "old", "new", "tests") if key not in entry]
        if missing and "problem" not in entry:
            entry["problem"] = f"line {number} has no {', '.join(missing)}"
        entries.append({"id": f"line {number}", "tests": [], **entry})
    return entries


def list_pending(queue):
    pending = []
    for path in sorted((queue / "breaks").glob("*.jsonl")):
        done = {result["id"] for result in read_results(queue / "results" / path.name)}
        for entry in read_breaks(path):
            if entry["id"] not in done:
                done.add(entry["id"])
                pending.append((path.stem, entry))
    return pending


@contextmanager
def hold_machine_slot():
    """Every queue on the machine shares these, so two prunes don't slow each other down."""
    SLOTS.mkdir(parents=True, exist_ok=True)
    files = [open(SLOTS / f"slot-{n}", "w") for n in range(max(1, (os.cpu_count() or 2) // 2))]
    try:
        while True:
            for file in files:
                try:
                    fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    continue
                yield
                return
            time.sleep(0.1)
    finally:
        for file in files:
            file.close()


def get_test_key(test_id):
    path, separator, name = test_id.partition(".py::")
    if not separator:
        return test_id
    return f"{path.replace('/', '.')}.{name.split('[')[0].replace('::', '.')}"


def count_undefined_names(source):
    found = checker.Checker(ast.parse(source)).messages
    return sum(isinstance(message, messages.UndefinedName) for message in found)


def apply_edit(entry, source):
    if source.count(entry["old"]) != 1:
        raise InvalidBreak(f"the old text occurs {source.count(entry['old'])} times, not once")
    broken = source.replace(entry["old"], entry["new"])
    if entry["path"].endswith(".py"):
        try:
            if count_undefined_names(broken) > count_undefined_names(source):
                raise InvalidBreak("the edit uses a name that doesn't exist")
        except SyntaxError as error:
            raise InvalidBreak(f"the edit is a syntax error: {error}") from error
    return broken


def find_changed_lines(source, broken):
    """The changed lines, widened to the whole statement, since coverage may record only part of one."""
    changed = set()
    matcher = difflib.SequenceMatcher(None, source.splitlines(), broken.splitlines(), autojunk=False)
    for tag, start, end, _, _ in matcher.get_opcodes():
        if tag == "insert":
            # The line before belongs to the code being added to; the one after may not.
            changed |= {start, start + 1}
        elif tag != "equal":
            changed |= set(range(start + 1, end + 1))
    statements = [node for node in ast.walk(ast.parse(source)) if isinstance(node, ast.stmt)]
    lines = set(changed)
    for line in changed:
        around = [node for node in statements if node.lineno <= line <= node.end_lineno]
        if not around:
            continue
        inner = max(around, key=lambda node: (node.lineno, -node.end_lineno))
        body = getattr(inner, "body", None)
        if isinstance(inner, (ast.FunctionDef, ast.AsyncFunctionDef)):
            # The def line runs at import; a call runs the body.
            lines.discard(line)
            lines |= {node.lineno for node in body}
        else:
            lines |= set(range(inner.lineno, (body[0].lineno - 1 if body else inner.end_lineno) + 1))
    return lines


class FlowMap:
    def __init__(self, settings):
        self.flow_tests = {get_test_key(test): test for test in settings["flow_tests"]}
        self.contexts = {}
        if settings["coverage"]:
            data = coverage.CoverageData(settings["coverage"])
            data.read()
            for path in data.measured_files():
                self.contexts[path] = data.contexts_by_lineno(path)

    def find_tests(self, path, lines):
        """The flow tests that run these lines, and a warning when the map can't name them all."""
        matches = [known for known in self.contexts if known.endswith("/" + path)]
        if not matches:
            return set(), "no flow test imports this file in-process"
        by_line = self.contexts[min(matches, key=len)]
        contexts = {context for line in lines for context in by_line.get(line, [])}
        keys = {get_test_key(context.split("|")[0]) for context in contexts if context}
        warning = "a changed line runs at import, so the map can't name every flow test" if "" in contexts else None
        return {self.flow_tests[key] for key in keys if key in self.flow_tests}, warning


def read_report(report):
    """Test key -> (display id, outcome, message). A parametrized test fails if any case does."""
    cases = {}
    if not report.exists():
        return cases
    for case in ElementTree.parse(report).iter("testcase"):
        folder, name = case.get("classname") or "", case.get("name") or ""
        is_vitest = "/" in folder or re.search(r"\.[jt]sx?$", folder)
        key = f"{folder}::{name}" if is_vitest else f"{folder}.{name.split('[')[0]}"
        problem = next((child for tag in ("failure", "error") if (child := case.find(tag)) is not None), None)
        if problem is not None:
            message = (problem.get("message") or problem.text or "").replace("\n", " ")[:300]
            cases[key] = (key, "failed", message)
        elif key not in cases or cases[key][1] == "skipped":
            cases[key] = (key, "skipped" if case.find("skipped") is not None else "passed", "")
    return cases


def run_tests(settings, tree, worker, tests, report):
    report.unlink(missing_ok=True)
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "SENTRY_DSN": ""}
    env |= {key: value.replace("{worker}", str(worker)) for key, value in settings["env"].items()}
    if settings["runner"] == "vitest":
        files = sorted({test.split("::")[0] for test in tests})
        extra = [*files, "--reporter=junit", f"--outputFile={report}", "--maxWorkers=1"]
    else:
        extra = [*tests, "-q", "--tb=line", "-p", "no:cacheprovider", f"--junitxml={report}"]
    limit = settings["time_limit_seconds"]
    with hold_machine_slot():
        process = subprocess.Popen(
            [*settings["command"], *extra], cwd=tree / settings["folder"], env=env, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True,
        )
        try:
            output, _ = process.communicate(timeout=limit)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.communicate()
            raise InvalidBreak(f"stopped after {limit} s without finishing") from None
    cases = read_report(report)
    if not cases:
        raise InvalidBreak(f"no test ran: {output[-600:]}")
    return cases


def judge_break(entry, tests, flow_tests, cases, settings):
    ignored = {get_test_key(test) for test in [*settings["ignore_tests"], *entry.get("skip", [])]}
    claims = {get_test_key(test) for test in tests}
    others = {get_test_key(test): test for test in [*flow_tests, *entry.get("also_run", [])]}
    caught_by = {}
    for key, (name, outcome, message) in cases.items():
        named = others.get(key) or (name if key.split("::")[0] in others else None)
        if named and outcome == "failed" and key not in claims | ignored and not CRASH.match(message):
            caught_by[named] = message
    verdicts, reasons, problem = {}, {}, None
    for test in tests:
        key = get_test_key(test)
        _, outcome, message = cases.get(key, (test, "missing", ""))
        if key in ignored or outcome in ("missing", "skipped"):
            verdicts[test] = "unclear"
            problem = f"{test} was {'on the ignore list' if key in ignored else outcome}"
        elif outcome == "passed":
            verdicts[test] = "misses_break"
        elif CRASH.match(message):
            verdicts[test], problem = "unclear", f"the edit crashed instead of changing behavior: {message}"
        else:
            verdicts[test], reasons[test] = "caught_elsewhere" if caught_by else "only_here", message
    return {"tests": verdicts, "failures": reasons, "caught_by": caught_by, "problem": problem}


def run_break(entry, settings, flow_map, tree, worker, report):
    if "problem" in entry:
        return {**entry, "tests": dict.fromkeys(entry["tests"], "unclear"), "caught_by": {}}
    started = time.monotonic()
    tests = entry["tests"]
    result = {"id": entry["id"], "path": entry["path"], "old": entry["old"], "new": entry["new"]}
    path = (tree / entry["path"]).resolve()
    source = None
    try:
        if not path.is_relative_to(tree):
            raise InvalidBreak("the path is outside the worktree")
        if not path.is_file():
            raise InvalidBreak("the file doesn't exist")
        source = path.read_text()
        broken = apply_edit(entry, source)
        flow_tests, warning = set(), "no flow-test map: only also_run was checked"
        if flow_map.contexts and entry["path"].endswith(".py"):
            lines = find_changed_lines(source, broken)
            result["lines"] = sorted(lines)
            flow_tests, warning = flow_map.find_tests(entry["path"], lines)
        flow_tests -= set(entry.get("skip", []))
        result |= {"flow_tests": len(flow_tests), "warning": warning}
        path.write_text(broken)
        wanted = list(dict.fromkeys([*tests, *entry.get("also_run", []), *sorted(flow_tests)]))
        cases = run_tests(settings, tree, worker, wanted, report)
        result |= judge_break(entry, tests, flow_tests, cases, settings)
    except (InvalidBreak, SyntaxError, ElementTree.ParseError) as error:
        result |= {"tests": dict.fromkeys(tests, "unclear"), "caught_by": {}, "problem": str(error)}
    finally:
        if source is not None:
            path.write_text(source)
    return {**result, "seconds": round(time.monotonic() - started, 1)}


def prepare_tree(queue, settings, worker):
    tree, ready = queue / "trees" / str(worker), queue / f"ready-{worker}"
    if tree.exists():
        subprocess.run(["git", "checkout", "-q", "--", "."], cwd=tree, check=True)
    else:
        ready.unlink(missing_ok=True)
        subprocess.run(
            ["git", "worktree", "add", "-q", "--detach", str(tree), settings["commit"]], cwd=settings["repo"],
            check=True,
        )
    if settings["setup"] and not ready.exists():
        subprocess.run(settings["setup"], shell=True, cwd=tree / settings["folder"], check=True)
    ready.touch()
    return tree


def work_queue(queue):
    settings = load_settings(queue)
    flow_map = FlowMap(settings)
    trees = [prepare_tree(queue, settings, worker) for worker in range(settings["workers"])]
    lock, running = threading.Lock(), set()

    def take_break():
        with lock:
            for group, entry in list_pending(queue):
                if (group, entry["id"]) not in running:
                    running.add((group, entry["id"]))
                    return group, entry
        return None

    def work_breaks(worker):
        while True:
            taken = take_break()
            if not taken:
                time.sleep(0.5)
                continue
            group, entry = taken
            try:
                result = run_break(entry, settings, flow_map, trees[worker], worker, queue / f"report-{worker}.xml")
            except Exception as error:
                result = {"id": entry.get("id"), "tests": dict.fromkeys(entry.get("tests", []), "unclear"),
                          "caught_by": {}, "problem": f"{type(error).__name__}: {error}"}
            if STOPPING.is_set():
                return
            with lock:
                with open(queue / "results" / f"{group}.jsonl", "a") as out:
                    out.write(json.dumps(result) + "\n")

    threads = [threading.Thread(target=work_breaks, args=(worker,)) for worker in range(settings["workers"])]
    for thread in threads:
        thread.start()


def is_running(queue):
    """The worker holds this lock for its whole life, so a reused process id can't fool it."""
    with open(queue / "queue.lock", "a") as file:
        try:
            fcntl.flock(file, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
    return False


def start_queue(queue):
    if is_running(queue):
        return "already running"
    (queue / "results").mkdir(exist_ok=True)
    with open(queue / "queue.log", "a") as log:
        subprocess.Popen(
            [sys.executable, __file__, "work", str(queue)], stdin=subprocess.DEVNULL, stdout=log, stderr=log,
            start_new_session=True,
        )
    return f"started; log in {queue / 'queue.log'}"


def stop_queue(queue):
    if not is_running(queue):
        return "not running"
    os.kill(int((queue / "queue.pid").read_text()), signal.SIGTERM)
    while is_running(queue):
        time.sleep(0.1)
    return "stopped"


def wait_for_group(queue, group):
    path = queue / "breaks" / f"{group}.jsonl"
    if not path.exists():
        sys.exit(f"no breaks file for {group}")
    text = path.read_text()
    if text and not text.endswith("\n"):
        with open(path, "a") as file:
            file.write("\n")
    ids = [entry["id"] for entry in read_breaks(path)]
    if repeated := sorted({name for name in ids if ids.count(name) > 1}):
        sys.exit(f"used twice: {', '.join(repeated)}. Only the first ran; give each retry a new id")
    stopped_checks = 0
    while left := [entry["id"] for name, entry in list_pending(queue) if name == group]:
        stopped_checks = 0 if is_running(queue) else stopped_checks + 1
        if stopped_checks > 5:
            sys.exit(f"the queue is not running, {len(left)} breaks left; see {queue / 'queue.log'}")
        time.sleep(1)
    return f"{group}: every break has a result"


def describe_queue(queue):
    lines = ["running" if is_running(queue) else "not running"]
    pending = [group for group, _ in list_pending(queue)]
    for path in sorted((queue / "breaks").glob("*.jsonl")):
        done = len(read_results(queue / "results" / path.name))
        lines.append(f"{path.stem}: {done} done, {pending.count(path.stem)} left")
    return "\n".join(lines)


def clean_queue(queue):
    stop_queue(queue)
    repo = load_settings(queue)["repo"]
    for tree in sorted((queue / "trees").glob("*")):
        subprocess.run(["git", "worktree", "remove", "--force", str(tree)], cwd=repo, check=True)
    return "worktrees removed; results kept"


def run_worker(queue):
    lock = open(queue / "queue.lock", "a")
    for _ in range(50):
        # `status` and `wait` take the lock for a moment to see whether it is free.
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except BlockingIOError:
            time.sleep(0.1)
    else:
        sys.exit("another worker holds this queue")
    (queue / "queue.pid").write_text(str(os.getpid()))

    def stop(*_):
        STOPPING.set()
        listing = subprocess.run(["ps", "-axo", "pid=,ppid="], capture_output=True, text=True).stdout
        for pid, parent in (map(int, line.split()) for line in listing.splitlines()):
            if parent == os.getpid():
                with suppress(ProcessLookupError, PermissionError):
                    os.killpg(pid, signal.SIGKILL)
        os._exit(0)

    signal.signal(signal.SIGTERM, stop)
    work_queue(queue)
    while True:
        signal.pause()


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    command, folder = sys.argv[1], Path(sys.argv[2]).resolve()
    if command == "work":
        run_worker(folder)
    elif command == "wait":
        print(wait_for_group(folder, sys.argv[3]))
    else:
        actions = {"start": start_queue, "status": describe_queue, "stop": stop_queue, "clean": clean_queue}
        print(actions[command](folder))
