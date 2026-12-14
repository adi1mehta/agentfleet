# How agentfleet fits together

agentfleet is one set of instructions, skills and hooks that every Claude Code and Codex session on a machine loads, plus the bridge: a local page that shows every session and what waits on its user.

## Terms

| Term | Means |
|---|---|
| Prime directives | `prime-directives/AGENTS.md`, the instructions every session reads from its start |
| Rules | `prime-directives/rules/*.md`, read when a session touches a file matching the rule's `paths:` list |
| Captain's log | `~/.agentfleet/captains-log.md`: the user's own repos, people and real examples, kept off the repo |
| Ship | A running session; its planet is the repo it works in, worktrees included |
| Hail | Something a ship waits on the user for: a question its turn ended on, an open picker, a permission prompt, or a pull request to mark ready and merge |
| Report | A turn's final message that isn't a question |
| Fleet log | `~/.agentfleet/fleet.db`, the SQLite file the hooks write and the bridge reads |

## Setup links every session to the clone, so the main checkout is live

`./setup` makes the home directory point at files in the clone, so a change reaches every session as soon as the clone's `main` is pulled. Running it again changes nothing; each file it replaces moves to `~/.agentfleet/backups/<time>/`.

| `setup` | Writes |
|---|---|
| `--host claude` | Links `~/.claude/CLAUDE.md` to `prime-directives/AGENTS.md`, and links `linear.md`, `rules/`, `hooks/` and the skills; registers the hooks in `~/.claude/settings.json` |
| `--host codex` | Writes `~/.codex/AGENTS.md` as a copy of the prime directives plus the captain's log, and links the skills; Codex gets no rules, `linear.md` or hooks |

Each hook is registered as `python3 <hook> || true`. A missing script makes Python exit 2, and exit 2 tells Claude Code to block the prompt, tool call or turn end, so the `|| true` keeps a broken link from stopping every session.

## Names stay in the captain's log, never in the repo

The repo is public, so the prime directives, skills and docs use neutral examples. The last line of `prime-directives/AGENTS.md` loads `@~/.agentfleet/captains-log.md` into Claude Code; `setup --host codex` appends the log to Codex's copy. `~/.agentfleet/` is its own git repository, which ignores `fleet.db*` and `fleet-log-errors.log`.

## Hooks record and remind; only one of them feeds the bridge

| Hook | Runs on | Does |
|---|---|---|
| `fleet-log.py` | `SessionStart`, `UserPromptSubmit`, `PreToolUse` on `AskUserQuestion`, `PermissionRequest`, `PostToolUse`, `PostToolUseFailure`, `Notification`, `Stop`, `SessionEnd` | Records ships, hails and reports in the fleet log; prints nothing, so it never answers or blocks; its errors go to `~/.agentfleet/fleet-log-errors.log` |
| `check-code-style.py` | `PostToolUse` on `Bash` | After a `git commit`, reports the branch's comment ratio and new names against `rules/code.md` |
| `list-merged-worktrees.py` | `UserPromptSubmit` | When the prompt says "merged", lists worktrees and branches whose pull request merged; extra folders to search go in `~/.agentfleet/repo-globs` |
| `remind-after-compaction.py` | `SessionStart` after a compaction | Puts the writing section of the prime directives and `rules/code.md` back in front of Claude |

## The bridge reads the fleet log, which only hooks and GitHub change

1. Each session's `fleet-log.py` writes a `ships` row per session and an `entries` row per hail or report into `~/.agentfleet/fleet.db`.
2. `bridge/serve.py` reads `claude agents --json` every few seconds, to learn which sessions run and whether each is busy, and marks a ship gone when its session no longer appears. About once a minute it asks `gh pr view` about each open PR hail and clears the ones GitHub shows merged or closed.
3. `bridge/index.html` fetches `/api/fleet` every few seconds and draws the chart, the hails and the reports.
4. The page's only writes mark reports read: `POST /api/entries/<id>/resolve` and `POST /api/reports/resolve?through=<id>`.

`bridge/fleet_log.py` is the one module that reads and writes the fleet log; the hook and the server both import it. What each hail and report means, and what clears it, is in `docs/bridge.md`.

## The bridge answers only its own pages on 127.0.0.1

`serve.py` listens on `127.0.0.1:1701`. It refuses a request whose `Host` isn't `127.0.0.1` or `localhost` on its port, and one whose `Origin` names another site, so a page on another site can't read the fleet log or clear entries, even through a DNS name rebound to 127.0.0.1. `~/.agentfleet/` is readable only by its owner.

## Specs are flow map artifacts; the docs describe what is built

A feature with more than a couple of states or actors starts as a flow map: an artifact outside the repo listing every path, which is updated while the paths get built. The PR that builds a path describes it here or in the feature's doc and marks it built on the map; once every path is built, the map is marked done.

## Trying a change

```
HOME=<scratch dir> ./setup --host claude
AGENTFLEET_HOME=<scratch dir> python3 bridge/serve.py --port 1702
uvx pytest tests -q
```

Use a scratch home for `setup`, never your own. The tests in `tests/test_bridge.py` pipe hook events into `hooks/fleet-log.py` and call the bridge's HTTP API, the way Claude Code and the page do.
