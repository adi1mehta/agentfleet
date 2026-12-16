# How agentfleet fits together

agentfleet is one set of instructions, skills and hooks that every Claude Code and Codex session on a machine loads, plus the bridge: a local page that maps every session, lists what each one needs from its user and shows its conversation.

## Terms

| Term | Means |
|---|---|
| Prime directives | `prime-directives/AGENTS.md`, the instructions every session reads from its start |
| Rules | `prime-directives/rules/*.md`, read when a session touches a file matching the rule's `paths:` list |
| Captain's log | `~/.agentfleet/captains-log.md`: the user's own repos, people and real examples, kept off the repo |
| Ship | A running session; its planet is the repo it is at, with the worktrees in `.claude/worktrees/` |
| Hail | Something that stops a ship until the user answers: a question its turn ended on, an open picker or a permission prompt |
| Asking to dock | A pull request a ship opened, from the end of that turn until it merges or closes |
| Report | A turn's final message that isn't a question; a ship can have several unread |
| Fleet log | `~/.agentfleet/fleet.db`, the SQLite file the hooks write and the bridge reads |
| Pairing link | The one-time link `serve.py` prints when it starts; the browser that opens it can read conversations, answer and dismiss |

## Setup links every session to the clone, so the main checkout is live

`./setup` makes the home directory point at files in the clone, so a change reaches every session as soon as the clone's `main` is pulled. Running it again changes nothing; each file it replaces moves to `~/.agentfleet/backups/<time>/`.

| `setup` | Writes |
|---|---|
| `--host claude` | Links `~/.claude/CLAUDE.md` to `prime-directives/AGENTS.md`, and links `linear.md`, `rules/`, `hooks/` and the skills; registers the hooks in `~/.claude/settings.json` |
| `--host codex` | Writes `~/.codex/AGENTS.md` as a copy of the prime directives plus the captain's log, and links the skills; Codex gets no rules, `linear.md` or hooks |

Each hook is registered as `python3 <hook> || true`. A missing script makes Python exit 2, and exit 2 tells Claude Code to block the prompt, tool call or turn end, so the `|| true` keeps a broken link from stopping every session.

## Names stay in the captain's log, never in the repo

The repo is public, so the prime directives, skills and docs use neutral examples. The last line of `prime-directives/AGENTS.md` loads `@~/.agentfleet/captains-log.md` into Claude Code; `setup --host codex` appends the log to Codex's copy. `~/.agentfleet/` is its own git repository, which ignores `fleet.db*` and `fleet-log-errors.log`.

## Hooks record and remind; one feeds the bridge and one carries your answers

| Hook | Runs on | Does |
|---|---|---|
| `fleet-log.py` | `SessionStart`, `UserPromptSubmit`, `PreToolUse` on `AskUserQuestion`, `PermissionRequest`, `PostToolUse`, `PostToolUseFailure`, `Notification`, `Stop`, `StopFailure`, `SessionEnd` | Records ships, hails, pull requests and reports in the fleet log; prints nothing, so it never answers or blocks; its errors go to `~/.agentfleet/fleet-log-errors.log` |
| `wait-for-bridge-answer.py` | `PermissionRequest`, with a one-day timeout | Waits while the picker or permission prompt stays open, asking the bridge every half second for your answer to that exact request; prints the answer as Claude Code's decision, or nothing once the prompt is answered in the terminal, dismissed, no bridge runs or its session ends |
| `check-code-style.py` | `PostToolUse` on `Bash` | After a `git commit`, reports the branch's comment ratio and new names against `rules/code.md` |
| `list-merged-worktrees.py` | `UserPromptSubmit` | When the prompt says "merged", lists worktrees and branches whose pull request merged; extra folders to search go in `~/.agentfleet/repo-globs` |
| `remind-after-compaction.py` | `SessionStart` after a compaction | Puts the writing section of the prime directives and `rules/code.md` back in front of Claude |

## The bridge reads the fleet log and keeps your answers in memory

1. Each session's `fleet-log.py` writes a `ships` row per session and an `entries` row per hail, pull request or report into `~/.agentfleet/fleet.db`.
2. `bridge/serve.py` reads `claude agents --json` every few seconds, to learn which sessions run and whether each is busy, and marks a ship gone when its session no longer appears. Claude Code also calls a session busy while a background task outlasts its turn, so the hooks record when a turn starts and ends (`ships.in_turn`): a finished ship's report or pull request shows while its background task runs. It asks `gh pr view` for a new pull request's title, then about once a minute whether each open one merged or closed, and clears those with the report that names them.
3. `GET /api/fleet` returns the planets, the ships with their states, and every open message in list order with its title; `fleet_log.read_fleet` decides all of that. A planet's number, which picks its look, is its repo's place in the order the log first saw them. `GET /api/done` returns the last cleared messages.
4. The page is plain JavaScript in five files that share one set of globals: `bridge.js` holds what is open, zoomed and searched, and draws the list; `map.js`, `messages.js` and `conversation.js` draw the rest; `page.js` has the shared helpers. Each part redraws only when its content changed, so your typing, focus and scroll position stay; ages such as "5 min" are updated in place.
5. `GET /api/ships/<session>/messages` returns a ship's conversation, which `bridge/transcript.py` reads from `~/.claude/projects/*/<session>.jsonl`. Transcripts reach hundreds of megabytes, so it reads back from the end until it has 40 messages. Its cursors are byte offsets: `before=` for the messages above, and `after=` for what is new, starting from the last message again: more tool calls raise its step count, and a picker that follows a note makes it a reply.
6. The page asks for the fleet every two seconds, along with the cleared messages or the conversation while either is open. Its writes clear messages (`POST /api/entries/resolve` with their ids, for a dismissal or reports read), put them back (`POST /api/entries/restore`) and answer a request (`POST /api/answers/<key>`).

Answers never pass through the fleet log, since any session can write it:

1. `fleet-log.py` stores a request key on each picker and permission hail: a hash of the session, the tool and its input. When that tool finishes, it closes the hail with the same key, and no other.
2. `wait-for-bridge-answer.py` finds its hail by that key, then sends `serve.py` the session, tool, input, hail id and a random code of its own on `POST /api/waits` every half second. The server works out the request key from the input and keeps the request in memory under a key made from it and the hook's code; a request not asked about for five seconds is dropped with any answer to it. When nothing listens on the port, the hook stops and the prompt stays in the terminal.
3. `GET /api/fleet` adds the request, with its full input, to the hail it names, only while one process asks about that hail; when a second one does, the hail shows no buttons and the bridge refuses answers to it. The page shows that input rather than the hail's text.
4. Your answer is checked against the request (every question of a picker answered; allow or deny for a command) and refused if the hail is already closed. It is held in memory until that hook's next ask takes it; the hook prints it and closes its hail. Only the hook that asked can take it, so the same command asked again later waits for its own answer.

`bridge/fleet_log.py` is the one module that reads and writes the fleet log; the hook and the server both import it. What each hail and report means, and what clears it, is in `docs/bridge.md`.

## The bridge answers only its own pages on 127.0.0.1, and shows conversations only to the paired browser

`serve.py` listens on `127.0.0.1:1701`. It refuses a request whose `Host` isn't `127.0.0.1` or `localhost` on its port, and one whose `Origin` names another site, so a page on another site can't read the fleet log or clear entries, even through a DNS name rebound to 127.0.0.1. `~/.agentfleet/` is readable only by its owner.

Every session runs as you and can reach 127.0.0.1, so answers need more than that. When `serve.py` starts it makes a pairing code and a separate page key, both random and kept only in memory, and prints `http://127.0.0.1:1701/#pair=<code>`. The page that opens the link trades the code for the key once (`POST /api/pair`), keeps the key in its own storage and sends it as `X-Bridge-Key`. Without it, every change, conversation and cleared message is refused, and `/api/fleet` returns names, repos and states only. A restart makes a new code and key.

A reply can quote text from anywhere, and the page that shows it can allow commands. So `page.js` formats replies with `marked`, shows any HTML in them as text, and passes the result through `DOMPurify`, which keeps text tags and `http(s)` links and drops images. The content policy `serve.py` sends with the page is the second line: no inline scripts or styles, and no requests except to the bridge, which is why the fonts and pictures are served from `bridge/vendor/fonts/` (with their licenses) and `bridge/art/`. Both libraries are copies in `bridge/vendor/`, with their version and license in the first lines; to update one, replace the file with the release's `lib/marked.umd.js` or `dist/purify.min.js`, without its source map line.

This doesn't stop a session that started the bridge itself and so saw the link, any process that listens on the bridge's port while the bridge is down, one that drives your own browser, or one that reads the key from your browser's files. `POST /api/waits` takes no key, since the hooks have none, so a session can also log a picker under another session's name and ask for its answer: you see an ordinary picker, and what you choose or type goes to that session. It can't get a command approved that the card doesn't show: the card spells out characters that are invisible or reorder the text, and ignores the mouse briefly when it takes another one's place. A session can also write the fleet log directly, and a row of the wrong shape there stops the page until the row is gone.

## Specs are flow map artifacts; the docs describe what is built

A feature with more than a couple of states or actors starts as a flow map: an artifact outside the repo listing every path, which is updated while the paths get built. The PR that builds a path describes it here or in the feature's doc and marks it built on the map; once every path is built, the map is marked done.

## Trying a change

```
HOME=<scratch dir> ./setup --host claude
AGENTFLEET_HOME=<scratch dir> python3 bridge/serve.py --port 1702
uvx --with playwright pytest tests -q
```

Use a scratch home for `setup`, never your own. The tests in `tests/test_bridge.py` pipe hook events into `hooks/fleet-log.py`, run `hooks/wait-for-bridge-answer.py` the way Claude Code does, call the bridge's HTTP API the way the page does, and click through the page in Chrome when `playwright` is installed. The answer hook finds the bridge on port 1701, or on `AGENTFLEET_BRIDGE_PORT` when that's set, which the tests use to reach a bridge on a free port.
