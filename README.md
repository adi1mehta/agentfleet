# agentfleet

<p align="center"><img src="https://media.giphy.com/media/eNjn0dffKMVzWJJrXH/giphy.gif" width="360" alt="Kirk buried in tribbles"><br><sub>GIFs from the official Star Trek channel on GIPHY</sub></p>

One set of instructions, skills and hooks for every Claude Code and Codex session you run. The bridge, a local page that shows every session's open questions in one place so none gets buried while five sessions run, is designed in `docs/flow-map.html` and not built yet.

## Install

<img src="https://media.giphy.com/media/UWzyJVlt59kZyF90YC/giphy.gif" width="240" alt="Sisko: Engage!">

```
git clone https://github.com/adi1mehta/agentfleet.git
cd agentfleet
./setup --host claude
./setup --host codex
```

Run either `setup` line, or both. Your sessions load the files in this clone, so keep it where you cloned it.

- **Claude Code:** `~/.claude/CLAUDE.md`, `linear.md`, `rules/`, the hooks and the skills become links into the clone, and the hooks are registered in `~/.claude/settings.json` if they aren't already.
- **Codex:** `~/.codex/AGENTS.md` is written from the prime directives plus your captain's log, and the skills are linked into `~/.codex/skills/`. The path rules, `linear.md` and the hooks are Claude Code only.
- **What it replaces:** each file it swaps out is moved to `~/.agentfleet/backups/<time>/`. Running `setup` again changes nothing.

To update, `git pull` in the clone; Codex also needs `./setup --host codex` again, since its `AGENTS.md` is a copy. To undo, delete the links and move the files back from `~/.agentfleet/backups/`.

## Prime directives

<img src="https://media.giphy.com/media/L3ut1TkDIqduYKM21D/giphy.gif" width="240" alt="Picard: I'm a role model.">

| File | When a session reads it |
|---|---|
| `prime-directives/AGENTS.md` | Every session, from the start |
| `prime-directives/rules/*.md` | When the session touches a file matching the rule's `paths:` list |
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
| `hooks/` | Claude Code hooks: a naming and comment check after each commit, a list of merged worktrees when you say "merged", and a reminder of the writing rules after compaction |
| `docs/flow-map.html` | Design and flow map for the bridge |

Extra folders for the merged-worktree hook to search go in `~/.agentfleet/repo-globs`, one glob per line.
