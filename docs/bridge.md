# The bridge

The bridge is a local page that lists every Claude Code session as a ship, grouped by what it needs from you, and opens a ship's channel: its conversation, with what it waits on you for at the end. Start it yourself with `python3 bridge/serve.py` (`--port` to move it off 1701), open the link it prints, and keep that tab. The tab's title counts the ships hailing you, such as "(2) Bridge".

## Pair your browser once per start

`serve.py` prints `To answer from the page, open this link once: http://127.0.0.1:1701/#pair=<code>`. Opening it gives that browser the bridge's key, and the address bar drops back to `http://127.0.0.1:1701/`. Until then the page lists names, repos and states, and asks you to open the link: no conversation, commands or buttons. The link works once; a restart prints a new one, and the page asks again.

## A ship is in one group at a time

Groups show in this order, with the longest wait first in each. When two apply, the higher one wins, except that a working ship with an open pull request stays under way until its turn ends.

| Group | A ship is in it when | It leaves when |
|---|---|---|
| Hailing you | It asked a question, opened a picker or needs permission | You answer or dismiss it |
| Asking to dock | Its turn ended and a pull request it created is open | GitHub shows the pull request merged or closed, or you dismiss it |
| Report in | Its turn ended with a message you haven't read | You open the ship and then leave it, or send it a prompt |
| Under way | It is in a turn, or a background task of its own still runs and nothing above applies | The turn ends, or the task does |
| Standing by | Nothing waits on you | You send it a prompt |

Each row shows the ship's name, the repo it is at, how long it has been waiting or in that state, and one line: the question or command, the pull request's number and title ("2 pull requests: 42, 43" for more than one), the first line of its last message, or your last prompt while it is under way.

Opening a ship never moves another one, and a hail that arrives while you read changes the list, not the open channel. When the page loads, the top ship is open. If the open ship exits, the channel says it left and stays empty until you pick another.

## Where each thing comes from and what clears it

| You see | It comes from | It clears when |
|---|---|---|
| A ship in the list | `claude agents --json`, read every few seconds, and the `SessionStart` hook | The session exits (`SessionEnd`) or drops out of `claude agents`; its log stays, so a resumed session that still has a pull request open asks to dock again |
| Under way, with your prompt's first line | `UserPromptSubmit`; a prompt that a background task or another session sent starts a turn without replacing your line or reading the report | The turn ends (`Stop`) and no background task runs |
| A question hail | `Stop` reads the turn's final message: the text under a Questions heading, a numbered line ending in "?" in its last section, or a last paragraph ending in "?" | You send the session your next prompt, answer a picker it opens, or dismiss it; it ends another turn on a question; or it exits. A turn that a background task or another session started leaves it open |
| A picker hail, with each question and its options | `PreToolUse` on `AskUserQuestion` | You send an answer or dismiss it on the bridge, it's answered or fails in the terminal (`PostToolUse`, `PostToolUseFailure`), the next prompt, or the turn ends |
| A permission hail naming the tool and its command, file or URL | `PermissionRequest`; a `permission_prompt` `Notification` adds one only when no picker or permission hail is open | You allow, deny or dismiss it on the bridge, the tool runs or fails, the next prompt, or the turn ends; the same request asked again replaces it |
| Answer buttons on a picker or permission hail | `wait-for-bridge-answer.py`, which waits on that exact request | As the hail; "Answer it in the terminal" shows instead when no hook waits on it, as for a permission hail added from a `Notification` or one asked while the bridge was down |
| A pull request, with "Open on GitHub" | `PostToolUse` on a `Bash` call that runs `gh pr create` as a command, at the start of a line or after `;`, `&`, `\|` or `(`, and prints a link; its title comes from GitHub within seconds | GitHub shows it merged or closed, checked about once a minute, or you dismiss it |
| A report | `Stop`: a final message with no question; or `StopFailure`: the API error that ended the turn. A newer one replaces it, so a ship has one | You leave the ship after the report was on screen in a visible tab, you send it a prompt, the pull request it names (by link, `repo#N` or `#N`) merges or closes, or the session exits |

## The channel shows what was said

It opens at the latest message, or at the first line of a finished reply that is taller than the pane. Scrolling up loads earlier messages, and new ones appear within about two seconds without moving you if you have scrolled up.

| You see | It is |
|---|---|
| A filled block | A prompt or slash command you typed, including one sent while the ship worked |
| Formatted text | A reply: the message that ended a turn, or the text that led to a picker |
| Small gray text | A note the ship wrote between tool calls |
| "14 steps" | That many tool calls; their input and output are not shown |
| A filled block under a gray question | Your answer to a picker, given here or in the terminal |
| "A background task finished", "Another session sent a message" | What started the turn when it wasn't you |

The text comes from the session's transcript, which Claude Code keeps under `~/.claude/projects/`. When the bridge can't find or read it, the channel shows the ship's last report instead. A record in a form it doesn't know is left out.

## Answering from the bridge

- **A picker** shows each question with its options and what each means; "(pick any)" marks a multi-select question. Type in the box under a question to give your own answer, or to ask something back: for a single-choice question it replaces the option you picked, for a multi-select one it joins them. Enter sends, and Shift+Enter starts a new line. Send stays greyed out until every question has an answer, and what you typed stays while you look at other ships. The session gets your answer as if you had picked it in the terminal.
- **A permission prompt** shows the session's description and the tool's full input: a `Bash` command in full with any other settings under it (such as `run_in_background`), any other tool's input as JSON. Allow runs it once; Deny tells the session "The user denied this on the bridge." Neither changes the session's permission rules.
- **Dismiss** takes a hail or a pull request off the bridge without answering it. A picker or permission prompt stays open in the terminal, and its waiting hook stops; a pull request stays open on GitHub.
- **The terminal still works.** The prompt is on screen there the whole time; answering it there clears the hail and stops the waiting hook.
- **"This was already answered, or the session stopped waiting for it"** shows when you answer a prompt that was answered in the terminal a moment before, or whose hook stopped. A prompt that a second process also asks about loses its buttons the same way.

## Known limits

- **A question left in the turn's text** is answered by your next prompt in the terminal; the channel says so.
- **Codex sessions don't show.** Ships come from `claude agents`, and only Claude Code runs the hooks.
- **A session started before `setup` registered `fleet-log.py`** shows as a ship that is only under way or standing by; its channel works.
- **A text question in another form is a report,** for example a question in the middle of the message.
- **A prefixed command isn't recognized as creating a PR,** for example `timeout 30 gh pr create`.
- **A bare `#N` in a report counts as the ship's pull request with that number,** whichever repo was meant, so the report is read when that one merges.
- **A pull request leaves the list with its ship.** It comes back if you resume the session.
- **Allowing a command in the terminal leaves its hail until the command finishes.** A click on the bridge in that time changes nothing.
- **A background agent's permission prompt loses its hail when the main turn ends.** It stays open in the terminal.
- **Pressing Esc while a background task runs** leaves the ship under way until the task or its next turn ends.
- **Denying in the terminal, or pressing Esc,** leaves the hail until your next prompt or the turn ends.
- **Restarting the bridge sends every waiting prompt back to the terminal,** since each hook stops when it finds no bridge.
- **A `claude -p` run that hits a permission prompt can wait while the bridge runs,** until you answer it on the bridge or the bridge marks its ship gone.
- **The pairing link doesn't stop everything:** see `docs/architecture.md` for what it leaves open.

## Checking a change

`uvx pytest tests -q` runs `tests/test_bridge.py`, which pipes hook events into `hooks/fleet-log.py`, writes transcripts, runs `hooks/wait-for-bridge-answer.py` and calls the bridge's HTTP API for each row above. The tests don't run the page's script: to check a change to it, run `AGENTFLEET_HOME=<scratch dir> python3 bridge/serve.py --port 1702` and open the link it prints. It lists your running sessions and reads their transcripts; add `CLAUDE_HOME=<scratch dir>` to leave those out. A waiting hook asks port 1701 unless the session runs with `AGENTFLEET_BRIDGE_PORT=1702`.
