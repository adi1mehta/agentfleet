# How agentfleet fits together

agentfleet is one set of instructions, skills and hooks that every Claude Code and Codex session on a machine loads, plus the bridge: a local page that maps every session, lists what each one needs from its user, shows its conversation and sends it orders.

## Terms

| Term | Means |
|---|---|
| Prime directives | `prime-directives/AGENTS.md`, the instructions every session reads from its start |
| Rules | `prime-directives/rules/*.md`, read when a session touches a file matching the rule's `paths:` list |
| Captain's log | `~/.agentfleet/captains-log.md`: the user's own repos, people and real examples, kept off the repo |
| Ship | A running session; its planet is the repo it is at, with the worktrees in `.claude/worktrees/` |
| Hail | Something that stops a ship until the user answers: a question its turn ended on, an open picker or a permission prompt |
| Mission | The sessions on one piece of work: a lead that starts it with the `agentfleet` command and the sessions that join it, shown together on the bridge with one briefing |
| Step | Something only the user can do, filed by a session with the `agentfleet` command, at a repo or on the machine; the ships that wait on it are its waiters, and it stays until it is done, dismissed or closed |
| Asking to dock | A pull request a ship opened, from its next report until it merges or closes |
| Order | What the user types to a ship on the bridge; the ship takes it as work, never as approval |
| Notice | What the bridge sends a ship when its pull request merges or closes, or another session closes a step it waits on; it starts the ship's next turn as an order would, but nobody typed it |
| Report | A turn's final message that isn't a question; a ship can have several unread |
| Briefing | What the bridge writes of a ship's reports of the day once it has two, with a model call that has no tools; read or not, the reports stay under it |
| Saved prune verdicts | `~/.agentfleet/prune-tests/<owner>/<repo>/verdicts.json`: why the last prune kept each test, so the next one can skip it |
| Fleet log | `~/.agentfleet/fleet.db`, the SQLite file the hooks write and the bridge reads |
| Pairing link | The one-time link `serve.py` opens in your default browser and prints when it starts; the browser that opens it can read conversations, answer, dismiss and send orders |

## Setup links every session to the clone, so the main checkout is live

`./setup` makes the home directory point at files in the clone, so a change reaches every session as soon as the clone's `main` is pulled. Running it again changes nothing; each file it replaces moves to `~/.agentfleet/backups/<time>/`.

| `setup` | Writes |
|---|---|
| `--host claude` | Links `~/.claude/CLAUDE.md` to `prime-directives/AGENTS.md`, and links `linear.md`, `rules/`, `hooks/` and the skills; registers the hooks in `~/.claude/settings.json`; links the `agentfleet` command into `~/.local/bin` and adds the permission rules that let sessions run it without asking |
| `--host codex` | Writes `~/.codex/AGENTS.md` as a copy of the prime directives plus the captain's log, and links the skills; Codex gets no rules, `linear.md` or hooks |

Each hook is registered as `python3 <hook> || true`. A missing script makes Python exit 2, and exit 2 tells Claude Code to block the prompt, tool call or turn end, so the `|| true` keeps a broken link from stopping every session. `wait-for-bridge-orders.py` wakes its session by exiting 2, so it is registered as `if [ -e <hook> ]; then python3 <hook>; fi`.

## Names stay in the captain's log, never in the repo

The repo is public, so the prime directives, skills and docs use neutral examples. The last line of `prime-directives/AGENTS.md` loads `@~/.agentfleet/captains-log.md` into Claude Code; `setup --host codex` appends the log to Codex's copy. `~/.agentfleet/` is its own git repository, which ignores `fleet.db*`, `fleet-log-errors.log` and `prune-tests/`.

## Hooks record and remind; one feeds the bridge and two wait for you

| Hook | Runs on | Does |
|---|---|---|
| `fleet-log.py` | `SessionStart`, `UserPromptSubmit`, `PreToolUse` on `AskUserQuestion`, `PermissionRequest`, `PostToolUse`, `PostToolUseFailure`, `Notification`, `Stop`, `StopFailure`, `SessionEnd` | Records ships, hails, pull requests, reports and the pages a ship made in the fleet log; prints nothing, except to send a ship back once when its reply ends on a question or leaves the user a step; its errors go to `~/.agentfleet/fleet-log-errors.log` |
| `wait-for-bridge-answer.py` | `PermissionRequest`, with a one-day timeout | Waits while the picker or permission prompt stays open, asking the bridge every half second for your answer to that exact request; prints the answer as Claude Code's decision, or nothing once the prompt is answered in the terminal or dismissed, or its session ends |
| `wait-for-bridge-orders.py` | `SessionStart` and `UserPromptSubmit`, in the background (`asyncRewake`), with a 23-day timeout | Waits for an order, asking the bridge every second, and starts a turn with it by exiting 2 |
| `check-code-style.py` | `PostToolUse` on `Bash` | After a `git commit`, reports the branch's comment ratio and new names against `rules/code.md` |
| `list-merged-worktrees.py` | `UserPromptSubmit` | When the prompt says "merged", lists worktrees and branches whose pull request merged; extra folders to search go in `~/.agentfleet/repo-globs` |
| `remind-after-compaction.py` | `SessionStart` after a compaction | Puts the writing section of the prime directives and `rules/code.md` back in front of Claude |

## The bridge reads the fleet log and keeps your answers in memory

1. Each session's `fleet-log.py` writes a `ships` row per session, an `entries` row per hail, pull request or report and a `pages` row per page the session made, and the `agentfleet` command a row per step and a `step_waiters` row per ship waiting on it, a `missions` row per mission and a `mission_members` row per session on one, into `~/.agentfleet/fleet.db`. The bridge adds a `briefings` row per ship or mission and day, and a `mission_notices` row when a mission's lead is to hear of a pull request. A ship's last order is `ships.last_order`; opening the log renames the column from `mission`, which held it before missions existed. Pages have their own table, so nothing that reads, clears or restores entries touches them.
2. `bridge/serve.py` reads `claude agents --json` every few seconds, to learn which sessions run and whether each is busy, and marks a ship gone when its session no longer appears. What a hook recorded after the list was asked for stands, and the log is locked while the list goes in. Claude Code also calls a session busy while a background task outlasts its turn, so the hooks record when a turn starts and ends (`ships.in_turn`): a finished ship's report or pull request shows while its background task runs. It asks `gh pr view` for a new pull request's title, then about once a minute whether each open one merged or closed, and clears those with the report that names them. It keeps which on the entry (`entries.outcome`: `merged` or `closed`), and leaves `entries.told_at` empty when a hook of the ship waits for orders, so the ship is told; otherwise it sets it at once. It keeps GitHub's answer on the entry (`entries.options`): draft, conflicts, the checks that failed, passed or still run, size and description.
3. `GET /api/fleet` returns the planets, the ships with their states, pages, missions and whether they take orders, the open missions that have a running ship, every open message in list order with its title, the orders no ship has taken yet, today's briefings with every report they cover, and an id of this start of the bridge, by which an open page notices a restart; `fleet_log.read_fleet` decides all of that. A planet's number, which picks its look, is its repo's place in the order the log first saw them.
4. The page is plain JavaScript in seven files that share one set of globals: `bridge.js` holds what is open, zoomed and searched, and draws the list; `map.js`, `messages.js`, `viewscreen.js`, `conversation.js` and `orders.js` draw the rest; `page.js` has the shared helpers. Each part redraws only when its content changed, so your typing, focus and scroll position stay; ages such as "5 min" are updated in place.
5. `GET /api/ships/<session>/messages` returns a ship's conversation, which `bridge/transcript.py` reads from `~/.claude/projects/*/<session>.jsonl`. Transcripts reach hundreds of megabytes, so it reads back from the end until it has 40 messages. Its cursors are byte offsets: `before=` for the messages above, and `after=` for what is new, starting from the last message again: more tool calls raise its step count, and a picker that follows a note makes it a reply.
6. The page asks for the fleet every two seconds, along with the conversation while one is open. Its writes clear messages (`POST /api/entries/resolve` with their ids, for a dismissal or reports read), put them back (`POST /api/entries/restore`), finish a step (`POST /api/steps/<id>/done`), answer a request (`POST /api/answers/<key>`), queue an order or take it back (`POST /api/ships/<session>/orders` and `/orders/cancel`), ask for a briefing to take in new reports now (`POST /api/ships/<session>/briefing` or `/api/missions/<id>/briefing`), end a mission (`POST /api/missions/<id>/end`), and write the day's summary (`POST /api/today`).

Answers never pass through the fleet log, since any session can write it:

1. `fleet-log.py` stores a request key on each picker and permission hail: a hash of the session, the tool and its input. When that tool finishes, it closes the hail with the same key, and no other.
2. `wait-for-bridge-answer.py` finds its hail by that key, then sends `serve.py` the session, tool, input, hail id and a random code of its own on `POST /api/waits` every half second. The server works out the request key from the input and keeps the request in memory under a key made from it and the hook's code; a request not asked about for five seconds is dropped with any answer to it. When nothing listens on the port, the hook keeps trying, so a restarted bridge can answer it. A scripted run (`claude -p`) stops there instead: it would wait for its hook with nobody to answer.
3. `GET /api/fleet` adds the request, with its full input, to the hail it names, only while one process asks about that hail; when a second one does, the hail shows no buttons and the bridge refuses answers to it. The page shows that input rather than the hail's text.
4. Your answer is checked against the request (every question of a picker answered; allow or deny for a command) and refused if the hail is already closed. It is held in memory until that hook's next ask takes it; the hook prints it and closes its hail. Only the hook that asked can take it, so the same command asked again later waits for its own answer.

## Orders wait in memory for the end of a turn

1. When a session starts and at each prompt, `wait-for-bridge-orders.py` writes an id of its own to its ship's row (`ships.orders_hook`) and asks `POST /api/orders/next` every second. It stops when a later hook's id replaces its own or the session ends, which works without a bridge too. Starting with the turn, not at its end, keeps a ship in reach when you interrupt the turn or an API error ends it, since Claude Code runs no `Stop` hook then. It waits only when `CLAUDE_CODE_ENTRYPOINT` is `cli`.
2. The page's order stays in the server's memory, as answers do, so only the paired browser can write one. The server refuses it unless the ship's hook has asked in the last five seconds, and keeps it until the ship takes it or the page takes it back. `ships.orders_returned_at` is set when a session starts or ends, when the session list no longer has it, and when an API error ends a turn; an order sent before that time is never handed over, so it can't run in a session you resume or fail one after another at a usage limit. `GET /api/fleet` marks it `returned`.
3. The server hands over the oldest order once the fleet log says the ship is between turns. In the same write it puts the ship in its turn, makes the order the ship's last and clears the question and reports that were open when it was sent, since `fleet-log.py` sees the woken turn as one the user didn't start.
4. The hook prints `transcript.ORDER_INTRODUCTION` and the order to stderr and exits 2. Claude Code wraps that in a notice that it isn't user input, and the introduction says the same in plain words: consent comes only through a picker. `transcript.py` finds the order by that introduction and shows it as a prompt.
5. A notice or a check lives in the fleet log, not in memory. A merge notice it is the ship's pull requests with an outcome and no `told_at`. The server goes to the log for one only when its last check found one for that ship, and hands it over only when no typed order waits. In the same write it sets `told_at` on each and puts the ship in its turn, but leaves the question, reports and last order alone. The text is a fixed introduction (`transcript.NOTICE_INTRODUCTION`) and the links, merged apart from closed, never a pull request's title or description, since anyone who can push to the repo writes those. A pull request that closed before `orders_returned_at` is `returned`, as an order is, and × sets `told_at` without telling the ship. A check or a step notice is a `step_waiters` row of a settled step with no `told_at`, and goes the same way after any merge notice: one per turn, with `transcript.STEP_NOTICE_INTRODUCTION` for a closed step and the order's introduction for a check, since you pressed Done. A mission's lead hears of its ships' pull requests through `mission_notices`: closing a ship's pull request adds a row for the lead when the ship is on an open mission, the lead is another session, and a hook of the lead waits for orders. Its `told_at` is the lead's own, so the ship's notice and the lead's line go and are taken back apart; the line names the ship, under a heading that asks the lead to update its plan and not clean up. An API error is a report with the event's `error` in `entries.options`; the start of the ship's next turn clears it, in `UserPromptSubmit` and in `fleet_log.start_ship_turn` for what the bridge sends.

A turn that would end on a question goes on instead: `fleet-log.py` prints a `block` decision that tells the ship to ask with `AskUserQuestion`, and keeps the reply in `ships.sent_back` until a picker opens or the turn ends. It does so once per question, and leaves the ship in its turn, so a queued order waits for the answer. A reply that leaves the user a step goes back the same way, for both reasons at once if it has both, unless the ship ran the command in that turn (`ships.used_steps`), waits on an open step, or the command isn't installed. That reply becomes a report as it goes back, so it stays whatever the ship does next, and the ship's closing line is added to it unless you have read it.

## Briefings are model calls the bridge makes, one session per ship or mission and day

`bridge/briefings.py` runs in a thread of `serve.py`. Every two seconds it looks for running ships on no mission, and open missions with a running ship, with reports today that their briefing hasn't taken in. A mission's reports are its ships' since each joined (`mission_members.joined_at`), and its prompts name the ship of each report. A ship or mission is due at once when it has two reports and no briefing yet, or when the page asked for it; otherwise when its last try is 30 minutes old. One call runs at a time, and the log is closed meanwhile, since every hook waits on its write lock.

| `briefings` column | Holds |
|---|---|
| `session_id`, `day` | The ship, or `mission:<id>` for a mission, and the local date |
| `model_session` | The Claude Code session the updates resume, set only when a call succeeds |
| `text` | The briefing, empty until the first call succeeds |
| `covered_until` | When the newest report it took in was written; adding to a report moves its time, so it is new again |
| `written_at`, `tried_at` | The last answer, and the last try, which the 30 minutes count from; `tried_at` is saved before each call, so an answer the log can't save still waits 30 minutes |
| `error` | Why the last try failed, cleared by the next answer |

Each call is `claude -p --tools "" --safe-mode --output-format json` with the rules as its system prompt, on the user's sign-in and default model. The first call of a day starts a session with `--session-id` and a new id, and includes the ship's last briefing from an earlier day, with the reports newer than its `covered_until` and the log's facts since its `written_at`, or else the day's. Later calls use `--resume` with only the reports newer than `covered_until`, plus the pull requests that merged or closed and the steps the ship waits on that were done or closed since `written_at`. Every prompt names the reports the user hasn't seen, so "Since you last looked" covers those. A resumed call that answers `NO CHANGE` keeps the text and moves `covered_until`. A failed call sets only `error`.

The calls run in `~/.agentfleet/briefings/`. `claude agents --json` lists them like any session, so `refresh_ships` skips sessions in that folder, and academy's `skills/academy/extract.py` skips their transcripts, whose prompts are agents' reports rather than what the user typed. `POST /api/today` makes one call with `--no-session-persistence`, with each ship's and open mission's briefing and the reports newer than it, a ship's reports from after it joined an open mission going with the mission's, or none when the day had no report, merge, close or done step, and returns the merges, closes and steps from the log beside the model's sentences.

## A mission stays open until its lead or the user ends it

`agentfleet mission '<name>'` starts a mission led by the session, or joins the open one by that name, and `agentfleet mission join '<name>'` joins only an open one; an index allows one open mission per name. `mission_members` has one row per session, so joining another mission moves it, and its `joined_at` stays when the session joins the same mission again. `agentfleet mission end`, or End on the bridge, sets `missions.ended_at`; the command ends the newest open mission whose `lead` is the session, so a lead that moved to another mission still ends its own; every notice the lead gets ends by asking it to run that once the work is done. A mission none of whose ships runs is left out of `GET /api/fleet` rather than ended, since one read of `claude agents --json` can miss a running session, and a resumed ship is back on it. The mission commands leave `ships.used_steps` alone, so a reply that leaves the user a step still goes back.

## Steps stay in the fleet log until somebody settles them

`bin/agentfleet` writes to the fleet log directly, so it needs no bridge. It takes the session's id from `CLAUDE_CODE_SESSION_ID` and the planet from that ship, and the step keeps that planet when the ship moves or leaves; `--machine` files it at `fleet_log.MACHINE_PLACE`, which no folder name can be. An index allows one open step per title and place, and filing an open title adds the session to its `step_waiters`, as `step join` does. `entries.session_id` is the session that wrote the step's text. `entries.outcome` says how a step was settled: `done`, `dismissed` or `closed: <reason>`. An open step always has a waiter, so opening the log gives one without any, such as a step from before `step_waiters` existed, the session that wrote its text.

Done and `step close` settle the step at once with `fleet_log.settle_step`, which sets `told_at` on each waiter that can't be told: the one that closed it, and any whose ship left or has no hook waiting for orders (`ships.orders_hook`). The rest wait in the log for their check or notice, so a restart keeps them. Putting the step back clears `told_at` on its waiters, so a check not yet taken is gone and the next Done asks again; when a ship has filed it again since, the old step stays settled and the waiters not yet told join the newer one. Only a step you did or dismissed can be put back, never one a session closed. A dismissed step tells nobody. Filing a settled title again starts a new step, and a session that files or joins a title gets `told_at` on that title's settled steps at the same place, since the newest one is what it waits on. Both texts quote the step line by line, and the notice quotes the reason too, since sessions wrote them.

`bridge/fleet_log.py` is the one module that reads and writes the fleet log, apart from the `briefings` table, which `bridge/briefings.py` keeps; the hooks, the server and the `agentfleet` command import it. `bridge/waiting.py` has what the two waiting hooks share. What each hail and report means, and what clears it, is in `docs/bridge.md`.

## The bridge answers only its own pages on 127.0.0.1, and shows conversations only to the paired browser

`serve.py` listens on `127.0.0.1:1701`. It refuses a request whose `Host` isn't `127.0.0.1` or `localhost` on its port, and one whose `Origin` names another site, so a page on another site can't read the fleet log or clear entries, even through a DNS name rebound to 127.0.0.1. `~/.agentfleet/` is readable only by its owner.

Every session runs as you and can reach 127.0.0.1, so answers need more than that. When `serve.py` starts it makes a pairing code and a separate page key, both random and kept only in memory, prints `http://127.0.0.1:1701/#pair=<code>` and opens it in the default browser. The page that opens the link trades the code for the key once (`POST /api/pair`), keeps the key in the browser's storage and sends it as `X-Bridge-Key`. Without it, every change and conversation is refused, and `/api/fleet` returns names, repos and states only. A restart makes a new code and key and opens the link again; every bridge tab in that browser reads the key from storage on each request, so they are all paired again, and the tab the restart opened closes itself when another answers on a `BroadcastChannel`. No key is saved on disk: a saved one would let any session that can write the fleet home add a key of its own.

A reply can quote text from anywhere, and the page that shows it can allow commands. So `page.js` formats replies, pull request descriptions and other ships' words with `marked`, shows any HTML in them as text, and passes the result through `DOMPurify`, which keeps text tags and `http(s)` links and drops images. The content policy `serve.py` sends with the page is the second line: no inline scripts or styles, and no requests except to the bridge, which is why the fonts and pictures are served from `bridge/vendor/fonts/` (with their licenses) and `bridge/art/`. Both libraries are copies in `bridge/vendor/`, with their version and license in the first lines; to update one, replace the file with the release's `lib/marked.umd.js` or `dist/purify.min.js`, without its source map line.

This doesn't stop a session that started the bridge itself and so saw the link, one that reads the link from the process list in the instant `open` has it, any process that listens on the bridge's port while the bridge is down, one that drives your own browser, or one that reads the key from your browser's files. `POST /api/waits` takes no key, since the hooks have none, so a session can also log a picker under another session's name and ask for its answer: you see an ordinary picker, and what you choose or type goes to that session. `POST /api/orders/next` takes none either, so a session can take an order meant for another ship, which then never gets it. It can't get a command approved that the card doesn't show: the card spells out characters that are invisible or reorder the text, and ignores the mouse briefly when it takes another one's place or the links above it move it. A session can also write the fleet log directly, and a row of the wrong shape there stops the page until the row is gone; the page links a page's title only to `https://claude.ai/` and a pull request only to `https://github.com/`, so a row it wrote can't send you elsewhere.

## Specs are flow map artifacts; the docs describe what is built

A feature with more than a couple of states or actors starts as a flow map: an artifact outside the repo listing every path, which is updated while the paths get built. The PR that builds a path describes it here or in the feature's doc and marks it built on the map; once every path is built, the map is marked done.

## Trying a change

```
HOME=<scratch dir> ./setup --host claude
AGENTFLEET_HOME=<scratch dir> python3 bridge/serve.py --port 1702
uvx --with playwright --with pytest-cov --with pyflakes pytest tests -q
```

Use a scratch home for `setup`, never your own. The tests in `tests/test_bridge.py` pipe hook events into `hooks/fleet-log.py`, run the two waiting hooks the way Claude Code does, call the bridge's HTTP API the way the page does, and click through the page in Chrome when `playwright` is installed. The waiting hooks find the bridge on port 1701, or on `AGENTFLEET_BRIDGE_PORT` when that's set, which the tests use to reach a bridge on a free port. The tests in `tests/test_run_mutations.py` run the prune-tests queue on a small repo they create, with its saved verdicts in a scratch home.
