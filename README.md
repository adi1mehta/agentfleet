# agentfleet

<p align="center"><img src="https://media.giphy.com/media/eNjn0dffKMVzWJJrXH/giphy.gif" width="360" alt="Kirk buried in tribbles"><br><sub>GIFs from the official Star Trek channel on GIPHY</sub></p>

One set of instructions, skills and hooks for every Claude Code and Codex session you run, and a bridge: a local page with your sessions grouped by mission and what each mission needs from you, so no question gets buried while five sessions run.

## Install

<img src="https://media.giphy.com/media/UWzyJVlt59kZyF90YC/giphy.gif" width="240" alt="Sisko: Engage!">

```
git clone https://github.com/adi1mehta/agentfleet.git
cd agentfleet
./setup --host claude
./setup --host codex
```

Run either `setup` line, or both. Your sessions load the files in this clone, so keep it where you cloned it.

- **Claude Code:** `~/.claude/CLAUDE.md`, `linear.md`, `rules/`, the hooks and the skills become links into the clone, and the hooks are registered in `~/.claude/settings.json` if they aren't already. The `agentfleet` command is linked into `~/.local/bin`, with a permission rule so sessions run it without asking.
- **Codex:** `~/.codex/AGENTS.md` is written from the prime directives plus your captain's log, and the skills are linked into `~/.codex/skills/`. Each path rule and `linear.md` is written there as a skill of its own, such as `agentfleet-rules-python`, because Codex can't load instructions by file path. `hooks/fleet-log.py` is registered in `~/.codex/hooks.json`, so the sessions you open in a terminal show on the bridge; the other hooks are Claude Code only.
- **Approve the Codex hooks once:** Codex runs a hook only after you trust it. The next time you open Codex in a terminal it says "Hooks need review"; choose "Review hooks" to read them, or "Trust all and continue". It asks again when an entry in `hooks.json` changes, not when the script does.
- **Codex runs two commands outside its sandbox without asking:** `agentfleet step` and `agentfleet steps`, so a session can file a step. The rule is in `~/.codex/rules/agentfleet.rules`; `setup` leaves a file there that you wrote alone. Every other `agentfleet` command, and one of these joined to another command or a redirect, stays in the sandbox.
- **What it replaces:** each file it swaps out is moved to `~/.agentfleet/backups/<time>/`. Running `setup` again changes nothing.

To update, `git pull` in the clone, then run `agentfleet bridge restart`. It also runs `setup` for each host this clone is set up for, which installs new hooks, skills and permissions and refreshes Codex's copies, `AGENTS.md` and the rule skills, and prints what changed. Without the bridge, run your `setup` lines again. To undo, delete the links and Codex's `agentfleet-linear` and `agentfleet-rules-*` skills, and move the files back from `~/.agentfleet/backups/`; the hooks `setup` registered in `~/.claude/settings.json` and `~/.codex/hooks.json` then do nothing until you remove them. Delete `~/.codex/rules/agentfleet.rules` too.

## Bridge

```
agentfleet bridge start
```

It runs on its own, so closing the terminal or ending the session that started it leaves it running; nothing starts it at login or after a crash. It opens its page in your default browser, which lets that browser answer, and each restart pairs that browser again. A session that starts it sees the pairing link too, which `docs/architecture.md` covers. `agentfleet bridge stop` stops it. Each Claude Code session is a ship, and the ships on one piece of work are a mission. The list holds the missions by what waits on you: questions, the steps only you can do, pull requests and reports; open one to read its briefing and answer what waits. New mission starts a lead session in the background, with screenshots if you paste them. Answer a picker, allow or deny a command, read a ship's conversation or send it orders there. `docs/bridge.md` says what each message means, where it comes from and what clears it.

## Prime directives

<img src="https://media.giphy.com/media/L3ut1TkDIqduYKM21D/giphy.gif" width="240" alt="Picard: I'm a role model.">

| File | When a session reads it |
|---|---|
| `prime-directives/AGENTS.md` | Every session, from the start |
| `prime-directives/rules/*.md` | When the session touches a file matching the rule's `paths:` list; Codex picks the rule's skill by its description, which names those paths |
| `prime-directives/linear.md` | Before filing, updating or closing a Linear issue, or starting work from one |

Examples in them are neutral. Your own repo names, teammates and real examples go in your captain's log, `~/.agentfleet/captains-log.md`. It stays on your machine with its own git history: Claude Code loads it through the last line of `AGENTS.md`, and `setup --host codex` appends it to Codex's `AGENTS.md`.

## Academy

<img src="https://media.giphy.com/media/Qtpdtlk9rpb8PKK0ih/giphy.gif" width="240" alt="Spock raises an eyebrow">

`/academy` reads your recent sessions and every project's memories, finds the corrections you keep repeating, and proposes changes: generic lessons as a draft PR to this repo, named ones to your captain's log. It writes nothing until you approve. Its ledger lives in `~/.agentfleet/academy/`. `academy/kobayashi-maru/` will hold the hard eval set; it is empty.

## Also here

| Path | What it is |
|---|---|
| `skills/runbook/` | Plans or runs a multi-PR project from a Linear runbook |
| `skills/prune-tests/` | Deletes unit tests that wouldn't catch a bug the flow tests miss |
| `skills/heal-codebase/` | Scans a repo for wrong results, hidden states and gaps in its tests, proves each one, and fixes the ones you pick |
| `hooks/` | Claude Code hooks: the fleet log the bridge reads, the two that bring back your answers and orders, a naming and comment check after each commit, a list of merged worktrees when you say "merged", and a reminder of the writing rules after compaction |
| `bin/agentfleet` | The command a session runs to file, list or close a step only you can do, and to start, join or end a mission; `agentfleet --help` explains it |
| `bridge/` | The bridge server, its page and pixel art, the transcript reader and the fleet log |
| `docs/architecture.md` | How setup, the hooks, the fleet log and the bridge fit together |
| `docs/bridge.md` | What the bridge shows, where each message comes from, and what clears it |

Extra folders for the merged-worktree hook to search go in `~/.agentfleet/repo-globs`, one glob per line.
