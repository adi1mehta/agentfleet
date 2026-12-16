# The bridge

The bridge is a local page with a pixel map of your Claude Code sessions and an inbox for what they need from you. Each repo is a planet, and each session is a ship at it. Start it yourself with `python3 bridge/serve.py` (`--port` to move it off 1701), open the link it prints, and keep that tab. The tab's title counts the hails waiting for you, such as "(2) Bridge".

## Pair your browser once per start

`serve.py` prints `To answer from the page, open this link once: http://127.0.0.1:1701/#pair=<code>`. Opening it gives that browser the bridge's key, and the address bar drops back to `http://127.0.0.1:1701/`. Until then the page shows the map and a list of ships with their repos and states, and asks you to open the link: no messages, conversations or answers. The link works once; a restart prints a new one, and the page asks again.

## One ship can have several messages open at once

The list on the left holds every open message. Its groups show in this order:

| Group | Holds | Order |
|---|---|---|
| Hailing you | Each question, picker and permission prompt that has stopped a ship | Longest wait first |
| Asking to dock | Each open pull request a ship created, from the end of the turn that opened it | Longest wait first |
| Reports in | Each turn's final message you haven't read; a ship's reports share one row with "+3 earlier" until you zoom to it | Newest first |

A hail's row leads with the picker's short label and its question. A report's row shows its first sentence and how the text goes on. The tabs above the list show one group at a time, and the search box keeps the messages that have every word you type in their text, ship or repo.

## Clicking a planet or a ship zooms the map and filters the list

Click one on the map, or its name in a message. The map zooms to it, and the list, the counts and the search cover only that planet or ship. The path in the map's corner, such as "All planets", "api", "checkout", zooms back out. A ship stays at its repo's planet in every folder of the repo and in the worktrees under its `.claude/worktrees/`. A planet keeps its look while other ships come and go, and a ship's engine burns while it is under way.

## A message opens as its own block

- **What opens by itself:** the first hail or docking request, when nothing else is open. A report never does, since opening it is what marks it read.
- **What you are reading stays open** when something new arrives. If it is answered or closed somewhere else meanwhile, it stays readable without its buttons and says so.
- **A card ignores the mouse for its first 0.7 seconds** when it takes another one's place, with its buttons dimmed, so a double click on one message can't press Allow on the next.
- **Reports:** zoom to a ship, click several, and each opens beside the rest. When you open another ship's message or zoom away, the ones you opened count as read and the others stay. "Mark read" and "Mark all 5 read" clear them without opening.
- **Undo** shows under the list after you dismiss a message or use a "Mark" button, until you open another message or change tabs. Once the ship has left, its messages stay in Done.
- **Done** lists the last 200 cleared messages, newest first. A report from a running ship has "Put it back" there.
- **"Open the conversation"** puts the ship's conversation in the map's place, with its hails at the end.

## Where each thing comes from and what clears it

| You see | It comes from | It clears when |
|---|---|---|
| A ship on the map | `claude agents --json`, read every few seconds, and the `SessionStart` hook | The session exits (`SessionEnd`) or drops out of `claude agents`; its log stays, so a resumed session that still has a pull request open asks to dock again |
| A ship under way, with your prompt's first line when you zoom to it | `UserPromptSubmit`; a prompt that a background task or another session sent starts a turn without replacing your line or reading the reports | The turn ends (`Stop`) and no background task runs |
| A question hail | `Stop` reads the turn's final message: the text under a Questions heading, a numbered line ending in "?" in its last section, or a last paragraph ending in "?" | You send the session your next prompt, answer a picker it opens, or dismiss it; it ends another turn on a question; or it exits. A turn that a background task or another session started leaves it open |
| A picker hail, with each question, its short label and its options | `PreToolUse` on `AskUserQuestion` | You send an answer or dismiss it on the bridge, it's answered or fails in the terminal (`PostToolUse`, `PostToolUseFailure`), the next prompt, or the turn ends |
| A permission hail naming the tool and its command, file or URL | `PermissionRequest`; a `permission_prompt` `Notification` adds one only when no picker or permission hail is open | You allow, deny or dismiss it on the bridge, the tool runs or fails, the next prompt, or the turn ends; the same request asked again replaces it |
| Answer buttons on a picker or permission hail | `wait-for-bridge-answer.py`, which waits on that exact request | As the hail; "Answer it in the terminal" shows instead when no hook waits on it, as for a permission hail added from a `Notification` or one asked while the bridge was down |
| A docking request, with "Open on GitHub" | `PostToolUse` on a `Bash` call that runs `gh pr create` as a command, at the start of a line or after `;`, `&`, `\|` or `(`, and prints a link; its title comes from GitHub within seconds | GitHub shows it merged or closed, checked about once a minute, or you dismiss it |
| A report | `Stop`: a final message with no question; or `StopFailure`: the API error that ended the turn | You leave its ship after opening it, mark it read, or send the ship a prompt, which reads all its reports; the pull request it names (by link, `repo#N` or `#N`) merges or closes; or the session exits |

## The conversation shows what was said

It opens at the latest message, or at the first line of a finished reply that is taller than the pane. Scrolling up loads earlier messages, and new ones appear within about two seconds without moving you if you have scrolled up.

| You see | It is |
|---|---|
| A filled block | A prompt or slash command you typed, including one sent while the ship worked |
| Formatted text | A reply: the message that ended a turn, or the text that led to a picker |
| Small gray text | A note the ship wrote between tool calls |
| "14 steps" | That many tool calls; their input and output are not shown |
| A filled block under a gray question | Your answer to a picker, given here or in the terminal |
| "A background task finished", "Another session sent a message" | What started the turn when it wasn't you |

The text comes from the session's transcript, which Claude Code keeps under `~/.claude/projects/`. When the bridge can't find or read it, the conversation shows the ship's last report instead. A record in a form it doesn't know is left out.

## Answering from the bridge

- **A picker** shows each question with its options and what each means; "(pick any)" marks a multi-select question. Type in the box under a question to give your own answer, or to ask something back: for a single-choice question it replaces the option you picked, for a multi-select one it joins them. Enter sends, and Shift+Enter starts a new line. Send stays greyed out until every question has an answer, and what you typed stays while you look at other messages. The card says "Sent" until the ship takes the answer, then the next hail or docking request opens. The session gets your answer as if you had picked it in the terminal.
- **A permission prompt** shows the session's description and the tool's full input: a `Bash` command in full with any other settings under it (such as `run_in_background`), any other tool's input as JSON. Characters that are invisible, look like a space or reorder the text around them show as their code, such as `\u{202e}`. Allow runs it once; Deny tells the session "The user denied this on the bridge." Neither changes the session's permission rules.
- **Dismiss** takes a hail or a pull request off the bridge without answering it. A picker or permission prompt stays open in the terminal, and its waiting hook stops, so after Undo you answer it there; a pull request stays open on GitHub.
- **The terminal still works.** The prompt is on screen there the whole time; answering it there clears the hail and stops the waiting hook.
- **"This was already answered, or the ship stopped waiting for it"** shows when you answer a prompt that was answered in the terminal a moment before, or whose hook stopped. A prompt that a second process also asks about loses its buttons the same way.

## Known limits

- **A question left in the turn's text** is answered by your next prompt in the terminal; its card says so.
- **Codex sessions don't show.** Ships come from `claude agents`, and only Claude Code runs the hooks.
- **A session started before `setup` registered `fleet-log.py`** shows as a ship that is only under way or standing by; its conversation works.
- **A text question in another form is a report,** for example a question in the middle of the message.
- **A prefixed command isn't recognized as creating a PR,** for example `timeout 30 gh pr create`.
- **A bare `#N` in a report counts as the ship's pull request with that number,** whichever repo was meant, so the report is read when that one merges.
- **A pull request leaves the list with its ship.** It comes back if you resume the session.
- **Allowing a command in the terminal leaves its hail until the command finishes.** A click on the bridge in that time changes nothing.
- **A background agent's permission prompt loses its hail when the main turn ends.** It stays open in the terminal.
- **Pressing Esc while a background task runs** leaves the ship under way until the task or its next turn ends.
- **Denying in the terminal, or pressing Esc,** leaves the hail until your next prompt or the turn ends.
- **Closing the tab leaves the reports you opened unread,** since only going to another ship or zooming away marks them.
- **Undo can bring back a hail you have since answered in the terminal.** It clears with your next prompt, or you dismiss it again.
- **Restarting the bridge sends every waiting prompt back to the terminal,** since each hook stops when it finds no bridge.
- **A `claude -p` run that hits a permission prompt can wait while the bridge runs,** until you answer it on the bridge or the bridge marks its ship gone.
- **The pairing link doesn't stop everything:** see `docs/architecture.md` for what it leaves open.

## Checking a change

`uvx --with playwright pytest tests -q` runs `tests/test_bridge.py`, which pipes hook events into `hooks/fleet-log.py`, writes transcripts, runs `hooks/wait-for-bridge-answer.py` and calls the bridge's HTTP API for each row above. With `playwright` and Chrome installed it also opens the page and clicks through it; without `playwright` those tests are skipped. To look at a change yourself, run `AGENTFLEET_HOME=<scratch dir> python3 bridge/serve.py --port 1702` and open the link it prints. It lists your running sessions and reads their transcripts; add `CLAUDE_HOME=<scratch dir>` to leave those out. A waiting hook asks port 1701 unless the session runs with `AGENTFLEET_BRIDGE_PORT=1702`.
