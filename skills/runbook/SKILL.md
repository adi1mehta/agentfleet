---
name: runbook
description: Plan or run a multi-session, multi-PR project from a Linear runbook document with a status board. Use when starting such a project, or when asked to pick the next item from a runbook.
---

# Runbook

## Writing one

Only for a Linear project worked across several sessions or PRs. A standalone
issue or ad-hoc task doesn't get one.

A Linear document in the project (not a repo file; the work spans repos), with:
- **Front matter:** what the Linear graph doesn't carry (missing blockers,
  ordering that lives only in prose), facts re-checked against `develop` that day,
  a local-stack preflight, and a deploy contract: the dwell time, the signals that
  end it, and the back-out.
- **A status board:** one row per work item, with its repo, gate, status and PR.
  Each row has its own Linear sub-issue, so Dev Done is tracked per item.
- **A gate per item:** what must be merged or deployed (and for how long) first.
  Gates are per item, not per phase; say so, or people wait for nothing.
- **A prompt per item** that a fresh session can run with no other context. Put
  operative facts in the prompt (what to do, what to check, where to stop). Leave
  out the evidence for them; it goes in the issue or the status-board row.

Group items so each is one PR a person can review. Too many small items cost more
than they save.

The design (user flows, decisions, spec) goes in a flow-map artifact; the runbook
holds phases and implementation detail. I review both before any item starts. As
items land, what they built moves into the repo's docs and is marked built on the
map.

## Working from one

1. Fetch the document fresh. Never write back from an earlier copy:
   `save_document` replaces the whole thing.
2. Pick the next open item whose gate is met. Check the gate against what has
   actually deployed, not only what Linear says has merged.
3. Do the item in a worktree; implement, review, raise the PR.
4. End the turn with my steps: a review checklist (what to look at, how to try
   it), then the merges, admin edits and releases in order with their gates. Then
   wait. When I report a step done, check what I send before moving on.
5. After I merge: clean up, then fetch the document again and update the row.
   Update the runbook whenever a decision or fact in it changes, without asking.
   Moving rows to another project's runbook carries every fact across; diff the
   two before deleting the old rows.
6. Then name the next unblocked item and wait for my go. Don't ask about starting
   a new session; context compacts.
