import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "skills" / "heal-codebase" / "search_states.py"


def test_search_prints_the_shortest_path_to_a_broken_rule_and_none_once_it_is_fixed():
    run = subprocess.run([sys.executable, str(SCRIPT)], check=True, capture_output=True, text=True, timeout=30)
    before, after = run.stdout.split("Checked again under the lock")
    assert "BROKEN  an order is never shipped and refunded" in before
    assert [line.split(". ")[1] for line in before.splitlines() if ". " in line] == [
        "ship checks that the order is open",
        "refund checks that the order is open",
        "ship is written",
        "refund is written",
    ]
    assert "holds   an order is never shipped and refunded" in after
    assert "BROKEN" not in after


def test_a_model_that_never_ends_stops_at_the_limit():
    code = "from search_states import search_states; search_states(0, lambda n: [('add one', n + 1)], [], limit=50)"
    run = subprocess.run([sys.executable, "-c", code], cwd=SCRIPT.parent, capture_output=True, text=True, timeout=30)
    assert run.returncode == 1
    assert "More than 50 states. Make the model smaller." in run.stderr
