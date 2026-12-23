import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

pytest.importorskip("pytest_cov")

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "skills" / "prune-tests" / "run_mutations.py"

APP = """import time


def get_price(seats, plan):
    if seats < 1:
        raise ValueError("no seats")
    price = seats * 10
    if plan == "yearly":
        price = price * 10
    return price


def record_sale(sales, seats):
    sales.append(seats)


def get_label(plan):
    return plan.title()
"""
UNIT = """import time

import pytest

from app import price


def test_zero_seats_are_refused():
    with pytest.raises(ValueError):
        price.get_price(0, "monthly")


def test_yearly_costs_ten_months():
    assert price.get_price(1, "yearly") == 100


def test_yearly_is_dearer():
    assert price.get_price(1, "yearly") > price.get_price(1, "monthly")


def test_label_is_capitalized():
    assert price.get_label("pro") == "Pro"


def test_sale_is_recorded():
    sales = []
    price.record_sale(sales, 3)
    assert sales == [3]


def test_label_is_text():
    assert isinstance(price.get_label("pro"), str)
"""
FLOW = """from app import price


def test_customer_sees_the_yearly_price():
    assert price.get_price(2, "yearly") == 200


def test_customer_sees_the_sale():
    sales = []
    price.record_sale(sales, 2)
    assert sales == [2]
"""
SALE_FLOW_ID = "tests/test_flow.py::test_customer_sees_the_sale"
FLOW_ID = "tests/test_flow.py::test_customer_sees_the_yearly_price"
UNIT_FILE = "tests/test_unit.py"
REFUSED = f"{UNIT_FILE}::test_zero_seats_are_refused"
YEARLY = f"{UNIT_FILE}::test_yearly_costs_ten_months"
LABEL = f"{UNIT_FILE}::test_label_is_capitalized"
TEXT = f"{UNIT_FILE}::test_label_is_text"


def run_git(repo, *args):
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        cwd=repo, check=True, capture_output=True,
    )


def run_script(queue, command, *args, timeout=60):
    env = {**os.environ, "HOME": str(queue.parent), "AGENTFLEET_HOME": str(queue.parent / "agentfleet")}
    return subprocess.run(
        [sys.executable, SCRIPT, command, queue, *args], env=env, capture_output=True, text=True, timeout=timeout
    )


def build_flow_map(repo):
    subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/test_flow.py", "--cov=app",
         "--cov-context=test", "--cov-report="],
        cwd=repo, check=True, capture_output=True,
        env={**os.environ, "COVERAGE_FILE": str(repo.parent / "flow.coverage")},
    )


def change_repo(repo, path, old, new):
    text = (repo / path).read_text()
    assert old in text
    (repo / path).write_text(text.replace(old, new, 1))
    run_git(repo, "commit", "-qam", "change")
    (repo.parent / "flow.coverage").unlink()
    build_flow_map(repo)


def plan_prune(queue, *tests):
    listing = queue / "candidates.txt"
    listing.write_text("".join(f"{test}\n" for test in tests))
    planned = run_script(queue, "plan", str(listing))
    assert planned.returncode == 0, planned.stderr
    return (queue / "judge.txt").read_text().split()


def run_saved_breaks(queue):
    run_script(queue, "start")
    waited = run_script(queue, "wait", "saved")
    assert waited.returncode == 0, waited.stderr


def save_verdicts(queue, *deletes):
    listing = queue / "deletes.txt"
    listing.write_text("".join(f"{test}\n" for test in deletes))
    saved = run_script(queue, "save", str(listing))
    assert saved.returncode == 0, saved.stderr


@pytest.fixture
def make_queue(tmp_path):
    repo = tmp_path / "repo"
    for name, body in {
        "app/__init__.py": "", "app/price.py": APP, "tests/test_unit.py": UNIT, "tests/test_flow.py": FLOW,
        "conftest.py": "",
    }.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(body)
    run_git(repo, "init", "-q")
    run_git(repo, "add", ".")
    run_git(repo, "commit", "-qm", "start")
    build_flow_map(repo)
    queues = []

    def make(name="queue", **settings):
        queue = tmp_path / name
        (queue / "breaks").mkdir(parents=True)
        (queue / "queue.json").write_text(json.dumps({
            "repo": str(repo), "commit": "HEAD", "workers": 2, "command": [sys.executable, "-m", "pytest"],
            "coverage": str(tmp_path / "flow.coverage"), "flow_tests": [FLOW_ID, SALE_FLOW_ID], **settings,
        }))
        queues.append(queue)
        return queue

    yield make
    for queue in queues:
        run_script(queue, "stop")


def write_breaks(queue, breaks, group="g1"):
    with open(queue / "breaks" / f"{group}.jsonl", "a") as out:
        for entry in breaks:
            out.write(json.dumps({"path": "app/price.py", **entry}) + "\n")


def read_results(queue, group="g1"):
    lines = (queue / "results" / f"{group}.jsonl").read_text().splitlines()
    return {result["id"]: result for result in map(json.loads, lines)}


def run_breaks(queue, breaks):
    write_breaks(queue, breaks)
    started = run_script(queue, "start")
    assert started.returncode == 0, started.stderr
    waited = run_script(queue, "wait", "g1")
    assert waited.returncode == 0, waited.stdout + waited.stderr + (queue / "queue.log").read_text()
    return read_results(queue)


def test_each_break_says_which_tests_notice(make_queue):
    results = run_breaks(make_queue(), [
        {"id": "yearly", "old": "price = price * 10", "new": "price = price * 9",
         "tests": [f"{UNIT_FILE}::test_yearly_costs_ten_months"]},
        {"id": "refusal", "old": "if seats < 1:", "new": "if False:",
         "tests": [f"{UNIT_FILE}::test_zero_seats_are_refused"]},
        {"id": "label", "old": "plan.title()", "new": "plan",
         "tests": [f"{UNIT_FILE}::test_label_is_text", f"{UNIT_FILE}::test_label_is_capitalized"]},
    ])

    assert results["yearly"]["tests"] == {f"{UNIT_FILE}::test_yearly_costs_ten_months": "caught_elsewhere"}
    assert list(results["yearly"]["caught_by"]) == [FLOW_ID]
    assert results["refusal"]["tests"] == {f"{UNIT_FILE}::test_zero_seats_are_refused": "only_here"}
    assert results["label"]["tests"] == {
        f"{UNIT_FILE}::test_label_is_text": "misses_break",
        f"{UNIT_FILE}::test_label_is_capitalized": "only_here",
    }


def test_a_repeat_is_caught_only_when_the_kept_test_fails(make_queue):
    kept, repeat = f"{UNIT_FILE}::test_yearly_is_dearer", f"{UNIT_FILE}::test_yearly_costs_ten_months"
    results = run_breaks(make_queue(flow_tests=[]), [
        {"id": "broad", "old": "price = price * 10", "new": "pass", "tests": [repeat], "also_run": [kept]},
        {"id": "narrow", "old": "price = price * 10", "new": "price = price * 9", "tests": [repeat],
         "also_run": [kept]},
    ])

    assert results["broad"]["tests"] == {repeat: "caught_elsewhere"}
    assert results["narrow"]["tests"] == {repeat: "only_here"}


def test_a_break_that_proves_nothing_is_unclear(make_queue):
    test = f"{UNIT_FILE}::test_yearly_costs_ten_months"
    results = run_breaks(make_queue(), [
        {"id": "absent", "old": "not in the file", "new": "x", "tests": [test]},
        {"id": "syntax", "old": "price = seats * 10", "new": "price = (", "tests": [test]},
        {"id": "same", "old": "price * 10", "new": "(price * 10)", "tests": [test]},
        {"id": "undefined", "old": "price = price * 10", "new": "price = get_missing()", "tests": [test]},
        {"id": "unknown", "old": "price = price * 10", "new": "price = 1", "tests": [f"{UNIT_FILE}::test_absent"]},
    ])

    assert {name: set(result["tests"].values()) for name, result in results.items()} == {
        "absent": {"unclear"}, "syntax": {"unclear"}, "undefined": {"unclear"}, "same": {"unclear"}, "unknown": {"unclear"},
    }
    assert all(result["problem"] for result in results.values())


def test_an_endless_loop_stops_at_the_time_limit(make_queue):
    test = f"{UNIT_FILE}::test_yearly_costs_ten_months"
    started = time.monotonic()
    results = run_breaks(make_queue(workers=1, time_limit_seconds=3), [
        {"id": "loop", "old": "price = seats * 10", "new": "price = 0\n    while True: time.sleep(0.01)", "tests": [test]},
        {"id": "next", "old": "price = price * 10", "new": "price = 1", "tests": [test]},
    ])

    assert results["loop"]["tests"] == {test: "unclear"}
    assert "3 s" in results["loop"]["problem"]
    assert results["next"]["tests"] == {test: "caught_elsewhere"}
    assert time.monotonic() - started < 40


def test_a_restarted_queue_continues_on_clean_code(make_queue):
    queue = make_queue(workers=1)
    test = f"{UNIT_FILE}::test_yearly_costs_ten_months"
    entry = {"id": "first", "old": "price = price * 10", "new": "price = 1", "tests": [test]}
    run_breaks(queue, [entry])
    run_script(queue, "stop")
    tree = queue / "trees" / "0" / "app" / "price.py"
    tree.write_text("broken by a killed run")

    results = run_breaks(queue, [{**entry, "id": "second"}])

    assert results["second"]["tests"] == {test: "caught_elsewhere"}
    assert len((queue / "results" / "g1.jsonl").read_text().splitlines()) == 2
    assert tree.read_text() == APP


def test_a_break_cannot_edit_outside_its_worktree(make_queue, tmp_path):
    test = f"{UNIT_FILE}::test_yearly_costs_ten_months"
    real = tmp_path / "repo" / "app" / "price.py"
    edit = {"old": "price = price * 10", "new": "price = 1", "tests": [test]}

    results = run_breaks(make_queue(), [
        {**edit, "id": "absolute", "path": str(real)},
        {**edit, "id": "parent", "path": "../../../repo/app/price.py"},
    ])

    assert [result["problem"] for result in results.values()] == ["the path is outside the worktree"] * 2


def test_a_malformed_line_gets_a_result_and_stops_nothing(make_queue):
    queue = make_queue()
    test = f"{UNIT_FILE}::test_yearly_costs_ten_months"
    (queue / "breaks" / "g1.jsonl").write_text(
        '{"id": "bad", \n{"id": "bare"}\n{"id": ["x"]}\n'
        '{"id": "null", "path": "app/price.py", "old": "a", "new": "b", "tests": null}\n'
        '{"id": "true", "path": "app/price.py", "old": "a", "new": "b", "tests": true}\n'
    )

    results = run_breaks(queue, [{"id": "good", "old": "price = price * 10", "new": "price = 1", "tests": [test]}])

    assert results["good"]["tests"] == {test: "caught_elsewhere"}
    assert "not valid JSON" in results["line 1"]["problem"]
    assert "old" in results["bare"]["problem"]
    assert "id" in results["line 3"]["problem"]
    assert "tests" in results["null"]["problem"]
    assert "tests" in results["true"]["problem"]


def test_wait_refuses_to_report_breaks_that_never_ran(make_queue):
    queue = make_queue()
    entry = {"id": "a", "old": "price = price * 10", "new": "price = 1",
             "tests": [f"{UNIT_FILE}::test_yearly_costs_ten_months"]}
    run_breaks(queue, [entry])
    with open(queue / "breaks" / "g1.jsonl", "a") as out:
        out.write(json.dumps({**entry, "id": "no newline", "path": "app/price.py"}))
    assert run_script(queue, "wait", "g1").returncode == 0
    assert "no newline" in read_results(queue)

    path = queue / "breaks" / "g1.jsonl"
    kept = path.read_text()
    path.write_text(kept.replace("price = 1", "price = 3", 1))
    assert "changed after it ran: a" in run_script(queue, "wait", "g1").stderr
    path.write_text(kept.replace("app/price.py", "app/other.py", 1))
    assert "changed after it ran: a" in run_script(queue, "wait", "g1").stderr
    path.write_text(kept)
    write_breaks(queue, [{**entry, "new": "price = 2"}])

    assert "used twice: a" in run_script(queue, "wait", "g1").stderr
    assert "no breaks file for g9" in run_script(queue, "wait", "g9").stderr


def test_a_break_cut_off_by_stop_runs_again(make_queue, tmp_path):
    queue = make_queue(workers=1)
    test = f"{UNIT_FILE}::test_yearly_costs_ten_months"
    marker = tmp_path / "running"
    slow = f"price = price * 10; open({str(marker)!r}, 'w'); time.sleep(2)"
    write_breaks(queue, [{"id": "slow", "old": "price = price * 10", "new": slow, "tests": [test]}])
    run_script(queue, "start")
    deadline = time.monotonic() + 20
    while not marker.exists():
        assert time.monotonic() < deadline, (queue / "queue.log").read_text()
        time.sleep(0.05)
    run_script(queue, "stop")
    assert not (queue / "results" / "g1.jsonl").exists()

    run_script(queue, "start")
    run_script(queue, "wait", "g1")

    assert read_results(queue)["slow"]["tests"] == {test: "misses_break"}


def test_a_line_added_at_the_end_of_a_function_finds_its_flow_tests(make_queue):
    test = f"{UNIT_FILE}::test_sale_is_recorded"
    append = "    sales.append(seats)\n"
    results = run_breaks(make_queue(), [
        {"id": "added", "old": append, "new": f"{append}    sales.clear()\n", "tests": [test]},
    ])

    assert results["added"]["tests"] == {test: "caught_elsewhere"}


def test_a_test_that_fails_without_the_break_catches_nothing(make_queue, tmp_path):
    repo = tmp_path / "repo"
    (repo / "tests" / "test_env.py").write_text("def test_needs_a_server():\n    assert False\n")
    run_git(repo, "add", ".")
    run_git(repo, "commit", "-qm", "env")
    test = f"{UNIT_FILE}::test_zero_seats_are_refused"
    edit = {"old": "if seats < 1:", "new": "if False:"}

    results = run_breaks(make_queue(), [{**edit, "id": "a", "tests": [test], "also_run": ["tests/test_env.py"]}])

    assert results["a"]["tests"] == {test: "only_here"}
    assert results["a"]["caught_by"] == {}


def test_a_candidate_cannot_make_a_flow_test_fail(make_queue, tmp_path):
    repo = tmp_path / "repo"
    (repo / "tests" / "test_leak.py").write_text(
        "from app import price\n\n\ndef test_refusal():\n    price.LEAK = True\n"
        "    try:\n        price.get_price(0, 'x')\n    except ValueError:\n        del price.LEAK\n        return\n"
        "    raise AssertionError\n\n\n"
        "def test_other():\n    assert not hasattr(price, 'LEAK')\n"
    )
    run_git(repo, "add", ".")
    run_git(repo, "commit", "-qm", "leak")
    results = run_breaks(make_queue(), [
        {"id": "a", "old": "if seats < 1:", "new": "if False:", "tests": ["tests/test_leak.py::test_refusal"],
         "also_run": ["tests/test_leak.py::test_other"]},
    ])

    assert results["a"]["tests"] == {"tests/test_leak.py::test_refusal": "only_here"}


def test_check_refuses_deletes_that_leave_a_break_unnoticed(make_queue, tmp_path):
    queue = make_queue(flow_tests=[])
    first, second = f"{UNIT_FILE}::test_yearly_costs_ten_months", f"{UNIT_FILE}::test_yearly_is_dearer"
    edit = {"old": "price = price * 10", "new": "pass"}
    run_breaks(queue, [
        {**edit, "id": "a", "tests": [first], "also_run": [second]},
        {**edit, "id": "b", "tests": [second], "also_run": [first]},
    ])
    deletes = tmp_path / "deletes.txt"

    deletes.write_text(f"{first}\n{second}\n")
    both = run_script(queue, "check", str(deletes))
    deletes.write_text(f"{first}\n")
    one = run_script(queue, "check", str(deletes))

    assert both.returncode == 1
    assert "break a: noticed only by tests on the list" in both.stderr
    assert one.returncode == 0, one.stderr

    for whole_file in (UNIT_FILE, f"{first} \n{second} "):
        deletes.write_text(f"{whole_file}\n")
        assert run_script(queue, "check", str(deletes)).returncode == 1
    deletes.write_text("tests/test_typo.py::test_x\n")
    assert "tests/test_typo.py::test_x" in run_script(queue, "check", str(deletes)).stdout


def test_check_counts_breaks_their_own_candidate_missed(make_queue, tmp_path):
    queue = make_queue(flow_tests=[])
    blind, noticing = f"{UNIT_FILE}::test_yearly_is_dearer", f"{UNIT_FILE}::test_yearly_costs_ten_months"
    results = run_breaks(queue, [
        {"id": "a", "old": "price * 10", "new": "price * 9", "tests": [blind], "also_run": [noticing]},
    ])
    assert results["a"]["tests"] == {blind: "misses_break"}
    deletes = tmp_path / "deletes.txt"
    deletes.write_text(f"{blind}\n{noticing}\n")

    assert run_script(queue, "check", str(deletes)).returncode == 1


def test_a_whole_file_can_be_skipped_or_ignored(make_queue):
    test = f"{UNIT_FILE}::test_yearly_costs_ten_months"
    edit = {"old": "price = price * 10", "new": "price = 1", "tests": [test], "also_run": ["tests/test_flow.py"]}

    skipped = run_breaks(make_queue(), [{**edit, "id": "a", "skip": ["tests/test_flow.py"]}])
    ignored = run_breaks(make_queue("ignoring", ignore_tests=["tests/test_flow.py"]), [{**edit, "id": "a"}])

    assert skipped["a"]["tests"] == ignored["a"]["tests"] == {test: "only_here"}


def test_a_folder_below_the_pytest_config_gives_verdicts(make_queue, tmp_path):
    repo = tmp_path / "repo"
    (repo / "back").mkdir()
    for name in ("app", "tests", "conftest.py"):
        run_git(repo, "mv", name, f"back/{name}")
    (repo / "pytest.ini").write_text("[pytest]\n")
    run_git(repo, "add", ".")
    run_git(repo, "commit", "-qm", "move")
    test = f"{UNIT_FILE}::test_label_is_capitalized"

    results = run_breaks(make_queue(folder="back", coverage=None), [
        {"id": "a", "path": "back/app/price.py", "old": "plan.title()", "new": "plan", "tests": [test]},
    ])

    assert results["a"]["tests"] == {test: "only_here"}


def test_setup_runs_outside_the_scripts_own_environment(make_queue, tmp_path, monkeypatch):
    monkeypatch.setenv("VIRTUAL_ENV", "/the/scripts/own")
    seen = tmp_path / "seen"
    test = f"{UNIT_FILE}::test_label_is_capitalized"
    queue = make_queue(workers=1, setup=f'echo "[$VIRTUAL_ENV] $NAME" > {seen}', env={"NAME": "db_{worker}"})

    run_breaks(queue, [{"id": "a", "old": "plan.title()", "new": "plan", "tests": [test]}])

    assert seen.read_text() == "[] db_0\n"


def test_a_detached_process_is_stopped_at_the_time_limit(make_queue, tmp_path):
    repo, pid_file = tmp_path / "repo", tmp_path / "pid"
    (repo / "tests" / "test_server.py").write_text(
        "import subprocess, time\n\n\ndef test_server():\n"
        "    child = subprocess.Popen(['sleep', '60'], start_new_session=True)\n"
        f"    open({str(pid_file)!r}, 'w').write(str(child.pid))\n    time.sleep(60)\n"
    )
    run_git(repo, "add", ".")
    run_git(repo, "commit", "-qm", "server")
    run_breaks(make_queue(time_limit_seconds=4), [
        {"id": "a", "old": "plan.title()", "new": "plan", "tests": ["tests/test_server.py::test_server"]},
    ])

    listing = subprocess.run(["ps", "-o", "stat=", "-p", pid_file.read_text()], capture_output=True, text=True)
    assert listing.stdout.strip() in ("", "Z")


def test_a_new_commit_is_what_gets_tested(make_queue, tmp_path):
    queue = make_queue(workers=1)
    test = f"{UNIT_FILE}::test_label_is_capitalized"
    run_breaks(queue, [{"id": "a", "old": "plan.title()", "new": "plan", "tests": [test]}])
    run_script(queue, "stop")
    path = tmp_path / "repo" / "app" / "price.py"
    path.write_text(APP.replace("plan.title()", "plan.capitalize()"))
    run_git(tmp_path / "repo", "commit", "-qam", "next")

    results = run_breaks(queue, [{"id": "b", "old": "plan.capitalize()", "new": "plan", "tests": [test]}])

    assert results["b"]["tests"] == {test: "only_here"}


def test_a_process_a_test_leaves_behind_is_stopped(make_queue, tmp_path):
    repo, pid_file = tmp_path / "repo", tmp_path / "pid"
    (repo / "tests" / "test_server.py").write_text(
        "import subprocess\n\n\ndef test_server():\n    child = subprocess.Popen(['sleep', '60'])\n"
        f"    open({str(pid_file)!r}, 'w').write(str(child.pid))\n"
    )
    run_git(repo, "add", ".")
    run_git(repo, "commit", "-qm", "server")
    run_breaks(make_queue(), [{"id": "a", "old": "plan.title()", "new": "plan",
                              "tests": ["tests/test_server.py::test_server"]}])

    listing = subprocess.run(["ps", "-o", "stat=", "-p", pid_file.read_text()], capture_output=True, text=True)
    assert listing.stdout.strip() in ("", "Z")


def test_a_failed_setup_runs_again_on_restart(make_queue, tmp_path):
    queue = make_queue(workers=1, setup=f"test -e {tmp_path / 'ready'}")
    test = f"{UNIT_FILE}::test_yearly_costs_ten_months"
    write_breaks(queue, [{"id": "a", "old": "price = price * 10", "new": "price = 1", "tests": [test]}])
    run_script(queue, "start")
    waited = run_script(queue, "wait", "g1")
    assert waited.returncode == 1
    assert "not running, 1 breaks left" in waited.stderr
    (tmp_path / "ready").touch()

    run_script(queue, "start")
    run_script(queue, "wait", "g1")

    assert read_results(queue)["a"]["tests"] == {test: "caught_elsewhere"}


def test_queues_share_the_machine_limit(make_queue, tmp_path):
    limit = max(1, (os.cpu_count() or 2) // 2)
    log = tmp_path / "runs.log"
    command = [sys.executable, "-c", (
        "import sys,time;s=time.time();time.sleep(0.5);"
        f"open({str(log)!r},'a').write(f'{{s}} {{time.time()}}\\n')"
    )]
    queues = [make_queue(name, workers=limit, command=command, coverage=None) for name in ("one", "two")]
    for queue in queues:
        write_breaks(queue, [{"id": str(n), "old": "seats * 10", "new": "1", "tests": ["x.py::x"]}
                             for n in range(limit)])
        run_script(queue, "start")
    for queue in queues:
        run_script(queue, "wait", "g1")

    runs = [tuple(map(float, line.split())) for line in log.read_text().splitlines()]
    assert len(runs) == 2 * limit
    assert max(sum(start <= moment < end for start, end in runs) for moment, _ in runs) <= limit


def test_clean_removes_the_worktrees_and_keeps_the_results(make_queue):
    queue = make_queue()
    run_breaks(queue, [{"id": "a", "old": "seats * 10", "new": "1", "tests": [f"{UNIT_FILE}::test_label_is_text"]}])

    run_script(queue, "clean")

    repo = json.loads((queue / "queue.json").read_text())["repo"]
    trees = subprocess.run(["git", "worktree", "list"], cwd=repo, capture_output=True, text=True).stdout
    assert len(trees.splitlines()) == 1
    assert read_results(queue)


VITEST = r"""#!/bin/sh
for arg; do case "$arg" in --outputFile=*) out=${arg#*=};; esac; done
fail=""; grep -q 'return 1' ui/seats.ts 2>/dev/null || grep -q 'return 1' seats.ts || fail='<failure message="expected 2 to be 1"/>'
cat > "$out" <<X
<testsuites><testsuite name="seats.test.ts">
<testcase classname="seats.test.ts" name="seats &gt; counts one [free]">$fail</testcase>
<testcase classname="page.test.ts" name="page &gt; shows the count">$fail</testcase>
</testsuite></testsuites>
X
"""


def test_vitest_tests_are_judged_by_file_and_title(make_queue, tmp_path):
    repo = tmp_path / "repo"
    (repo / "ui").mkdir()
    (repo / "ui" / "seats.ts").write_text("export const count = () => { return 1 }\n")
    run_git(repo, "add", ".")
    run_git(repo, "commit", "-qm", "ui")
    fake = tmp_path / "vitest"
    fake.write_text(VITEST)
    fake.chmod(0o755)
    test = "seats.test.ts::seats > counts one [free]"

    results = run_breaks(make_queue(runner="vitest", command=[str(fake), "run"], folder="ui", coverage=None), [
        {"id": "count", "path": "ui/seats.ts", "old": "return 1", "new": "return 2", "tests": [test],
         "also_run": ["page.test.ts"]},
    ])

    assert results["count"]["tests"] == {test: "caught_elsewhere"}
    assert list(results["count"]["caught_by"]) == ["page.test.ts::page > shows the count"]


@pytest.fixture
def pruned(make_queue):
    """A finished prune that kept two tests and deleted one."""
    queue = make_queue()
    run_breaks(queue, [
        {"id": "a", "old": "if seats < 1:", "new": "if False:", "tests": [REFUSED]},
        {"id": "b", "old": "plan.title()", "new": "plan", "tests": [LABEL]},
        {"id": "c", "old": "price = price * 10", "new": "price = 1", "tests": [YEARLY]},
    ])
    save_verdicts(queue, YEARLY)
    run_script(queue, "stop")
    return make_queue("next")


def test_the_next_prune_skips_kept_tests_whose_code_is_unchanged(pruned, tmp_path):
    change_repo(tmp_path / "repo", "app/price.py", "import time", "import time\n\nLIMIT = 3")

    assert plan_prune(pruned, REFUSED, LABEL, YEARLY, TEXT) == [YEARLY, TEXT]
    assert not (pruned / "breaks" / "saved.jsonl").exists()


def test_an_edited_test_or_function_reruns_a_break_that_still_applies(pruned, tmp_path):
    repo = tmp_path / "repo"
    change_repo(repo, "app/price.py", "    if seats < 1:", "    seats = int(seats)\n    if seats < 1:")
    change_repo(repo, UNIT_FILE, "def test_label_is_capitalized():\n", "def test_label_is_capitalized():\n    assert 1\n")

    assert plan_prune(pruned, REFUSED, LABEL) == []
    run_saved_breaks(pruned)
    assert plan_prune(pruned, REFUSED, LABEL) == []
    assert json.loads((pruned / "plan.json").read_text()) == {REFUSED: "kept", LABEL: "kept"}


def test_a_test_is_judged_again_when_its_break_no_longer_applies(pruned, tmp_path):
    change_repo(tmp_path / "repo", "app/price.py", "return plan.title()", "return plan.strip().title()")

    assert plan_prune(pruned, REFUSED, LABEL) == [LABEL]


def test_moved_code_and_tests_keep_their_verdicts(pruned, tmp_path):
    repo = tmp_path / "repo"
    (repo / "app" / "plans").mkdir()
    run_git(repo, "mv", "app/price.py", "app/plans/cost.py")
    run_git(repo, "mv", UNIT_FILE, "tests/test_cost.py")
    for path in ("tests/test_cost.py", "tests/test_flow.py"):
        text = (repo / path).read_text()
        (repo / path).write_text(text.replace("from app import price", "from app.plans import cost as price"))
    change_repo(repo, "app/plans/cost.py", "import time", "import time\n\nLIMIT = 3")
    moved = [test.replace(UNIT_FILE, "tests/test_cost.py") for test in (REFUSED, LABEL)]

    assert plan_prune(pruned, *moved) == []
    assert not (pruned / "breaks" / "saved.jsonl").exists()


def test_a_new_flow_test_reruns_the_saved_break(pruned, tmp_path):
    new_flow = "tests/test_flow.py::test_customer_sees_the_label"
    change_repo(
        tmp_path / "repo", "tests/test_flow.py", "def test_customer_sees_the_sale",
        "def test_customer_sees_the_label():\n    assert price.get_label('pro') == 'Pro'\n\n\n"
        "def test_customer_sees_the_sale",
    )
    settings = json.loads((pruned / "queue.json").read_text())
    settings["flow_tests"].append(new_flow)
    (pruned / "queue.json").write_text(json.dumps(settings))

    assert plan_prune(pruned, REFUSED, LABEL) == []
    assert [entry["tests"] for entry in map(json.loads, open(pruned / "breaks" / "saved.jsonl"))] == [[LABEL]]
    run_saved_breaks(pruned)

    assert plan_prune(pruned, REFUSED, LABEL) == [LABEL]


def test_a_rerun_that_still_needs_the_test_keeps_it(pruned, make_queue, tmp_path):
    change_repo(
        tmp_path / "repo", "tests/test_flow.py", 'assert price.get_price(2, "yearly") == 200',
        'assert price.get_price(2, "yearly") == 200, "two seats"',
    )

    assert plan_prune(pruned, REFUSED) == []
    run_saved_breaks(pruned)
    assert plan_prune(pruned, REFUSED) == []

    save_verdicts(pruned)
    third = make_queue("third")
    assert plan_prune(third, REFUSED, LABEL) == []
    assert not (third / "breaks" / "saved.jsonl").exists()


def test_check_refuses_to_delete_a_test_on_a_saved_verdict(pruned, tmp_path):
    change_repo(tmp_path / "repo", UNIT_FILE, "def test_label_is_capitalized():\n", "def test_label_is_capitalized():\n    assert 1\n")
    plan_prune(pruned, REFUSED, LABEL)
    plan_prune(pruned, TEXT)
    deletes = pruned / "deletes.txt"
    for listed, named in ((REFUSED, REFUSED), (LABEL, LABEL), (UNIT_FILE, REFUSED)):
        deletes.write_text(f"{listed}\n")
        refused = run_script(pruned, "check", str(deletes))
        assert refused.returncode == 1
        assert f"{named}: not judged in this prune" in refused.stderr


def test_a_test_judged_again_loses_its_old_verdict(pruned, make_queue):
    run_breaks(pruned, [{"id": "a", "old": "plan.title()", "new": "plan", "tests": [LABEL]}])
    save_verdicts(pruned, LABEL)

    assert plan_prune(make_queue("third"), REFUSED, LABEL) == [LABEL]


def test_a_copy_of_the_code_or_test_does_not_carry_the_verdict(pruned, tmp_path):
    repo = tmp_path / "repo"
    (repo / "app" / "copy.py").write_text((repo / "app" / "price.py").read_text())
    (repo / "tests" / "test_copy.py").write_text((repo / UNIT_FILE).read_text())
    run_git(repo, "add", ".")
    change_repo(repo, "app/price.py", "return plan.title()", "return plan.strip().title()")

    assert plan_prune(pruned, LABEL, "tests/test_copy.py::test_zero_seats_are_refused") == [
        LABEL, "tests/test_copy.py::test_zero_seats_are_refused",
    ]


def test_a_new_commit_does_not_reuse_old_reruns(pruned, tmp_path):
    repo = tmp_path / "repo"
    change_repo(repo, UNIT_FILE, "def test_label_is_capitalized():\n", "def test_label_is_capitalized():\n    assert 1\n")
    plan_prune(pruned, LABEL)
    run_saved_breaks(pruned)
    assert plan_prune(pruned, LABEL) == []
    run_script(pruned, "stop")
    change_repo(repo, UNIT_FILE, "    assert 1\n", "    return\n")

    save_verdicts(pruned)
    assert plan_prune(pruned, LABEL) == []
    run_saved_breaks(pruned)

    assert plan_prune(pruned, LABEL) == [LABEL]


def test_folders_and_worktrees_find_their_own_verdicts(pruned, make_queue, tmp_path):
    repo = tmp_path / "repo"
    run_git(repo, "worktree", "add", "-q", "--detach", str(tmp_path / "other"))

    assert plan_prune(make_queue("worktree", repo=str(tmp_path / "other")), REFUSED) == []
    assert plan_prune(make_queue("folder", folder="ui"), REFUSED) == [REFUSED]


def test_a_file_that_does_not_parse_only_affects_its_own_tests(pruned, tmp_path):
    repo = tmp_path / "repo"
    (repo / "tests" / "test_broken.py").write_text("def test_x(:\n")
    run_git(repo, "add", ".")
    run_git(repo, "commit", "-qm", "broken")

    assert plan_prune(pruned, REFUSED, "tests/test_broken.py::test_x") == ["tests/test_broken.py::test_x"]


def test_windows_line_endings_can_be_saved(make_queue, tmp_path):
    repo = tmp_path / "repo"
    (repo / "app" / "price.py").write_bytes(APP.replace("\n", "\r\n").encode())
    run_git(repo, "commit", "-qam", "crlf")
    queue = make_queue()
    run_breaks(queue, [{"id": "a", "old": "def get_label(plan):\n    return plan.title()",
                        "new": "def get_label(plan):\n    return plan", "tests": [LABEL]}])
    save_verdicts(queue)

    assert plan_prune(make_queue("next"), LABEL) == []


def test_a_missing_coverage_map_is_refused(make_queue, tmp_path):
    queue = make_queue(coverage=str(tmp_path / "moved.coverage"))
    listing = tmp_path / "list.txt"
    listing.write_text(f"{REFUSED}\n")

    for command in (["start"], ["plan", str(listing)], ["save", str(listing)]):
        refused = run_script(queue, *command)
        assert refused.returncode == 1
        assert "moved.coverage doesn't exist" in refused.stderr


def test_setup_keeps_saved_verdicts_out_of_the_captains_log_repo(tmp_path):
    env = {**os.environ, "HOME": str(tmp_path), "AGENTFLEET_HOME": str(tmp_path / "agentfleet")}
    subprocess.run([ROOT / "setup", "--host", "claude"], env=env, check=True, capture_output=True)
    (tmp_path / "agentfleet" / "prune-tests").mkdir()
    (tmp_path / "agentfleet" / "prune-tests" / "verdicts.json").write_text("{}")

    status = subprocess.run(
        ["git", "status", "--porcelain", "-uall"], cwd=tmp_path / "agentfleet", capture_output=True, text=True
    ).stdout
    assert "captains-log.md" in status
    assert "prune-tests/" not in [line[3:15] for line in status.splitlines()]
