# The bridge

The bridge is a local page that shows every Claude Code session as a ship in orbit around its repo's planet, with what each one waits on you for. Start it with `python3 bridge/serve.py` (`--port` to move it off 1701) and open `http://127.0.0.1:1701`.

## A ship's color says whether it waits on you

| Ship color | Means |
|---|---|
| Blue | Working on your last prompt |
| Red | Waits on you: a hail is open |
| Green | Finished with a report you haven't read |
| Gray | Idle crew, with nothing waiting on you |

A hail turns a ship red even while it works, since a picker or permission prompt stops the turn. A PR hail turns it red only once its turn ends.

## Each hail and report has one source and one thing that clears it

| You see | It comes from | It clears when |
|---|---|---|
| A ship joins its repo's planet | `claude agents --json`, read every few seconds, and the `SessionStart` hook | The session exits (`SessionEnd`) or drops out of `claude agents` |
| The ship turns blue, showing your prompt's first line | `UserPromptSubmit` | The turn ends (`Stop`) |
| A question hail | `Stop` reads the turn's final message: the text under a Questions heading, a numbered line ending in "?" in its last section, or a last paragraph ending in "?" | You send the session your next prompt, or it exits |
| A picker hail, with each question and its options | `PreToolUse` on `AskUserQuestion` | The picker is answered or fails (`PostToolUse`, `PostToolUseFailure`), your next prompt, or the turn ends |
| A permission hail naming the tool and its command, file or URL | `PermissionRequest`; a `permission_prompt` `Notification` adds one only when no picker or permission hail is open | The tool runs or fails, your next prompt, or the turn ends |
| A PR hail with "Open the PR" | `PostToolUse` on a `Bash` call that runs `gh pr create` as a command, at the start of a line or after `;`, `&`, `\|` or `(`, and prints a PR link | GitHub shows the PR merged or closed, checked about once a minute |
| The session's message about its PR, on the PR hail | `Stop`: a final message that names one of the session's open PRs by link, `repo#N` or `#N` replaces the hail's text instead of becoming a report | As the PR hail |
| A report under "Reports", newest first | `Stop`: a final message with no question | You mark it read, "Mark all read" clears the reports on screen, or the session exits |
| The idle-crew count | Ships with nothing open | Clicking it steps through the idle ships on the chart |

## Known limits

- **You answer in the session.** The bridge only reads, apart from marking reports read.
- **Codex sessions don't show.** Ships come from `claude agents`, and only Claude Code runs the hooks.
- **A session started before `setup` registered `fleet-log.py`** shows as a ship with no hails or reports.
- **A text question in another form is a report,** for example a question in the middle of the message.
- **A prefixed command isn't recognized as creating a PR,** for example `timeout 30 gh pr create`.
- **A later message about a PR replaces the earlier one** on its hail; another session's message about the PR stays a report.
- **A bare `#N` meaning an issue** lands on the session's open PR with the same number.

## Checking a change

`uvx pytest tests -q` runs `tests/test_bridge.py`, which pipes hook events into `hooks/fleet-log.py` and calls the bridge's HTTP API for each row above. To see the page, run `AGENTFLEET_HOME=<scratch dir> python3 bridge/serve.py --port 1702` and open `http://127.0.0.1:1702`.
