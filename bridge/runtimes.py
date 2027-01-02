"""The module that lists, starts, stops and resumes the sessions of each `ships.runtime`."""
import claude_code

RUNTIMES = {"claude": claude_code}


def find_runtime(db, session_id):
    ship = db.execute("SELECT runtime FROM ships WHERE session_id = ?", (session_id,)).fetchone()
    return RUNTIMES[ship["runtime"] if ship else "claude"]
