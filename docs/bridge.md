# The bridge

The bridge is a local page that shows every Claude Code session as a ship in orbit around its repo's planet, with what each one waits on you for, and lets you answer it there. Start it yourself with `python3 bridge/serve.py` (`--port` to move it off 1701), open the link it prints, and keep that tab.

## Pair your browser once per start

`serve.py` prints `To answer from the page, open this link once: http://127.0.0.1:1701/#pair=<code>`. Opening it gives that browser the bridge's key, and the address bar drops back to `http://127.0.0.1:1701/`. Until then the page shows a dashed note asking you to open the link, and Allow, Deny, Send, Dismiss and Mark read are greyed out. The link works once; a restart prints a new one, and the page asks again.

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
| A picker hail, with each question and its options | `PreToolUse` on `AskUserQuestion` | You send an answer or dismiss it on the bridge, it's answered or fails in the terminal (`PostToolUse`, `PostToolUseFailure`), your next prompt, or the turn ends |
| A permission hail naming the tool and its command, file or URL | `PermissionRequest`; a `permission_prompt` `Notification` adds one only when no picker or permission hail is open | You allow, deny or dismiss it on the bridge, the tool runs or fails, your next prompt, or the turn ends; the same request asked again replaces it |
| Answer buttons on a picker or permission hail | `wait-for-bridge-answer.py`, which waits on that exact request | As the hail; "Answer it in the terminal" shows instead when no hook waits on it, as for a permission hail added from a `Notification` or one asked while the bridge was down |
| A PR hail with "Open the PR", linking only to `https://github.com/` | `PostToolUse` on a `Bash` call that runs `gh pr create` as a command, at the start of a line or after `;`, `&`, `\|` or `(`, and prints a PR link | GitHub shows the PR merged or closed, checked about once a minute, or you dismiss it |
| The session's message about its PR, on the PR hail | `Stop`: a final message that names one of the session's open PRs by link, `repo#N` or `#N` replaces the hail's text instead of becoming a report | As the PR hail |
| A report under "Reports", newest first | `Stop`: a final message with no question | You mark it read, "Mark all read" clears the reports on screen, or the session exits |
| The idle-crew count | Ships with nothing open | Clicking it steps through the idle ships on the chart |

## Answering from the bridge

- **A picker** shows each question with its options as buttons; "(pick any)" marks a multi-select question. Type in the box under a question to give your own answer: for a single-choice question it replaces the button you picked, for a multi-select one it joins them. Send stays greyed out until every question has an answer. The session gets your answer as if you had picked it in the terminal.
- **A permission prompt** shows the session's description and the tool's full input: a `Bash` command in full with any other settings under it (such as `run_in_background`), any other tool's input as JSON. Allow runs it once; Deny tells the session "The user denied this on the bridge." Neither changes the session's permission rules.
- **Dismiss** takes a hail off the bridge without answering it. A picker or permission prompt stays open in the terminal, and its waiting hook stops.
- **The terminal still works.** The prompt is on screen there the whole time; answering it there clears the hail and stops the waiting hook.
- **"This was already answered, or the session stopped waiting for it"** shows when you answer a prompt that was answered in the terminal a moment before, or whose hook stopped. A prompt that a second process also asks about loses its buttons the same way.

## Known limits

- **A question left in the turn's text** is answered by your next prompt in the terminal.
- **Codex sessions don't show.** Ships come from `claude agents`, and only Claude Code runs the hooks.
- **A session started before `setup` registered `fleet-log.py`** shows as a ship with no hails or reports.
- **A text question in another form is a report,** for example a question in the middle of the message.
- **A prefixed command isn't recognized as creating a PR,** for example `timeout 30 gh pr create`.
- **A later message about a PR replaces the earlier one** on its hail; another session's message about the PR stays a report.
- **A bare `#N` meaning an issue** lands on the session's open PR with the same number.

- **Allowing a command in the terminal leaves its hail until the command finishes.** A click on the bridge in that time changes nothing.
- **Denying in the terminal, or pressing Esc,** leaves the hail until your next prompt or the turn ends.
- **Restarting the bridge sends every waiting prompt back to the terminal,** since each hook stops when it finds no bridge.
- **A `claude -p` run that hits a permission prompt can wait while the bridge runs,** until you answer it on the bridge or the bridge marks its ship gone.
- **The pairing link doesn't stop everything:** see `docs/architecture.md` for what it leaves open.

## Checking a change

`uvx pytest tests -q` runs `tests/test_bridge.py`, which pipes hook events into `hooks/fleet-log.py`, runs `hooks/wait-for-bridge-answer.py` and calls the bridge's HTTP API for each row above. To see the page, run `AGENTFLEET_HOME=<scratch dir> python3 bridge/serve.py --port 1702` and open the link it prints. A waiting hook asks port 1701 unless the session runs with `AGENTFLEET_BRIDGE_PORT=1702`.
