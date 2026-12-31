---
name: academy
description: Periodic pass over recent agent sessions and all project memories. Finds corrections the user keeps repeating, promotes generic learnings into the prime directives, rules or skills, moves examples that name the user's repos or people into the captain's log, prunes memories those now cover, and trims the root file. Proposes everything first; writes nothing until approved. Use when asked to run the academy, dream, consolidate memory, or review recurring corrections.
---

# Academy

Memory collects corrections one repo at a time. This pass decides, with evidence,
which ones are generic and moves them to where every repo sees them.

## 1. Gather

1. Decide which repos this run covers (all, or the ones the user names).
   `~/.agentfleet/academy/last-run` holds one `<repo> <date>` line per repo; a repo's start
   date is its own line. A repo with no line starts 30 days ago.
2. Extract the user's own messages since then into a scratch directory, once per
   start date:
   `python3 -I ~/.claude/skills/academy/extract.py --since <date> --out <scratch>/sessions [--project <repo>]`
   `<repo>` is the folder name without the user prefix, e.g. `projects-web`.
3. Read `~/.claude/CLAUDE.md`, `~/.claude/rules/*.md`, `~/.claude/linear.md`,
   `~/.agentfleet/captains-log.md`, and every
   `~/.claude/projects/*/memory/` folder (the `MEMORY.md` index and each file) from
   disk. The copy of CLAUDE.md loaded at session start may be stale.
4. Read gstack's learnings: `~/.gstack/projects/*/learnings.jsonl`. These are
   pitfalls and patterns gstack skills logged after reviews; only gstack skills read
   them. A generic one (a testing or naming lesson, not a fact about one codebase)
   gets promoted like a memory. Don't edit these files; report promotions and
   duplicate project folders (the same repo under an old and a new org slug).

Sessions run from a worktree are filed under their repo, and their memories are
saved in the repo's own memory folder. Messages starting `/<skill>` mark where a skill was
invoked.

If the messages total more than about 300KB, fan out: one subagent per repo reads
that repo's sessions and returns its recurring corrections. Otherwise read them
yourself. Memories past about 200KB get the same: one subagent per large folder
returns a verdict per file (keep, merge, stale, covered, promote) and a proposed
index in the scratch directory. Check every promotion yourself against the session
evidence; subagents propose about twice what the evidence supports. Reading is
better than keyword counts; use counts only to size a theme.

A theme about cost or duration (review length, test runs) barely shows in the user's
messages. Measure it from the session JSONLs instead:
`python3 -I ~/.claude/skills/academy/measure.py <session.jsonl>...` lists each review
or ship skill run with its wall time, tool calls and subagents.

## 2. Find recurring corrections

A correction is the user telling me something I should already have known: "did you
run review?", "too many comments", "do this in a worktree", "what is this function
name". For each theme, record:
- roughly how many times it came up, and in which projects
- two or three quotes, verbatim
- whether `CLAUDE.md` or `rules/` already has a rule for it

Then check `~/.agentfleet/academy/ledger.md`. It lists each rule that has been broken since
it was written: the rule, the dates it was broken, and what was changed after each
time. A guideline missed again after it was already rewritten needs a different
approach (a pass/fail example from a real session, a place in the hand-back
checklist), not stronger wording or a harder line.

### Feedback on the user's own skills

For every session that ran a skill from `~/.claude/skills/` that the user wrote (not
gstack, not a plugin), read the whole session, including my replies and the prompts
I gave subagents: the session JSONL under `~/.claude/projects/`, text and `Agent`
tool calls only. Look for:
- corrections the user made while the skill ran
- decisions I made that the skill didn't cover, and whether the user accepted them
- workarounds I invented mid-run (a helper script, a changed limit)

Each becomes a proposed edit to that skill's `SKILL.md`.

## 3. Classify

**Generic** if any is true:
- the theme came up in two or more projects
- it is about how I work (git, tone, tests, review, Linear, autonomy), not about a
  codebase
- the same memory exists in two or more project folders

**Specific** if it is a fact about one repo: its data, traps, people, external
services or past incidents.

Then, for each:

| Case | Action |
|---|---|
| Generic, root already covers it, still being missed | Sharpen the guideline: state the intent more plainly and add a pass/fail example from the session where it was missed. Being in the file is not enough, but a harder rule is not the fix. |
| Generic, not covered | Add to the root file, a path-scoped file in `~/.claude/rules/` (only matters for some files), or a skill (a workflow started on purpose). |
| Generic memory, now covered | Delete the memory and its `MEMORY.md` line. |
| Specific | Keep. Merge duplicates within a folder. |
| Several root rules that say the same thing, or that one principle would cover | Merge them into the principle. |

Also flag contradictions: between root and a project CLAUDE.md, between a memory and
root, or a rule that fights a harness instruction.

## 4. Trim the root file

Every run includes a trim pass over `~/.claude/CLAUDE.md`, even when nothing new is
added. Everything in it loads every session and competes for attention. There is no
word limit, because a limit invites padding up to it; the aim is the fewest words
that still carry the intent.

**Write guidelines, not rules.** The user prefers principles that leave room for
judgment. A rule is rigid, so any sensible exception counts as breaking it; a
guideline states the intent and why, so a case it didn't foresee can still be
handled well.
- State the intent ("comments are rare and explain why"), then a pass/fail example.
  A number or threshold, if kept, is a heuristic for judging, not a line.
- Turn "never X" and "always Y" into the reason behind them, unless the action is
  destructive or irreversible, where a firm line is right.
- Several rules with one reason behind them become that one guideline.

**Trim:**
- Say each thing once. If a learning is a case of an existing guideline, add it as
  that guideline's example, not as a new bullet.
- Cut anything that only applies to one repo; propose moving it to that repo's
  CLAUDE.md.
- A guideline that is never missed may be the file doing its job. Don't cut it for
  being quiet.
- Cut "why" paragraphs to a clause. Keep pass/fail examples; they are what make a
  guideline stick.
- Rules that only matter for some files go in `~/.claude/rules/<topic>.md` with a
  `paths:` frontmatter list. They load when a matching file is touched. `@import`
  doesn't help: it loads at start, and so does a rules file without `paths:`.
- Guidance for one kind of task that touches no file (Linear) goes in
  `~/.claude/<topic>.md`, with one root line saying when to read it.
- Workflows go in a skill. Only its description loads at start.
- A rule that must act before any file is touched (like "test first") stays in root.

## 5. Propose

The prime directives, rules and skills live in the agentfleet repo that
`~/.claude/CLAUDE.md` links to; the captain's log is `~/.agentfleet/captains-log.md`.
Make the proposed repo changes on a branch in a worktree of that repo, never in its
main checkout: every session loads the main checkout. Draft log changes in a scratch
copy. Report:
1. The recurring corrections table (theme, count, projects, a quote).
2. What changes in the root file and rules, with the root file's word count before
   and after so growth is visible.
3. Memories to delete, to promote and to keep, by folder.
4. Proposed edits to the user's own skills, with the session evidence for each.
5. Contradictions found.

A lesson whose example names the user's repos, people, customers or PR numbers goes
into the directives with a neutral example, and the real one into the captain's log.

Plain language, as the root file asks. Then stop and wait for approval.

## 6. Apply (after approval)

Git versions everything but memories: the repo for the directives, rules and skills,
and `~/.agentfleet` for the captain's log and the academy's own files.

1. Commit the repo branch, push it and open a draft PR. The changes go live when the
   user merges it and the main checkout pulls `main`.
2. Copy each memory you will delete, and its folder's `MEMORY.md`, to
   `~/.agentfleet/academy/deleted-memories/<date>/<project folder>/`.
3. Apply the approved log changes and memory edits to each file as it is now: other
   sessions write memory while you wait for approval.
4. Delete the approved memories and their `MEMORY.md` lines.
5. Update `~/.agentfleet/academy/ledger.md` with the guidelines found broken this run
   and what changed for each.
6. In `~/.agentfleet/academy/last-run`, set today's date on the line of each repo this
   run covered. Leave the other lines alone.
7. Commit `~/.agentfleet` ("academy <date>"). To go back, revert that commit or the PR;
   deleted memories are copied back from `deleted-memories/`.
8. List exactly what changed.
