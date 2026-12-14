# agentfleet

One set of instructions, skills and hooks for every Claude Code and Codex session you run, and (soon) a local bridge that shows every session's open questions in one place.

## What's here

| Path | What it is |
|---|---|
| `prime-directives/` | The instructions every session loads: `AGENTS.md`, path-scoped `rules/` and `linear.md`. Examples in them are neutral. |
| `skills/` | `academy` (reviews recent sessions and memories, and proposes changes to the directives), `runbook`, `prune-tests` |
| `hooks/` | Claude Code hooks: naming and comment check after a commit, merged-worktree list, reminder after compaction |
| `academy/kobayashi-maru/` | The hard eval set (empty for now) |
| `docs/flow-map.html` | Design and flow map for the bridge |
| `setup` | Links everything into one runtime |

Your own repo names, teammates and real examples go in your captain's log, `~/.agentfleet/captains-log.md`. It stays on your machine with its own git history; Claude Code loads it through the last line of the directives, and `setup --host codex` appends it to Codex's `AGENTS.md`. Extra folders for the merged-worktree hook to search go in `~/.agentfleet/repo-globs`, one glob per line.

## Install

`setup` backs up each file it replaces to `~/.agentfleet/backups/<time>/` before linking the repo's copy in its place, and a second run changes nothing.

```
./setup --host claude
./setup --host codex
```
