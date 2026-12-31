---
name: heal-codebase
description: Scan a repo for wrong results, records that reach a state nobody intended, rules kept in two places, and features that can break with every test green. Proves each finding, ranks them for the user to pick from, then fixes the picks in small pull requests. Use when asked to heal, clean up or audit a codebase, or for a periodic quality pass.
---

# Heal a codebase

A finding is something you made happen: a failing test, a command and its output, or a
case in real data. A list of things that look wrong is not a scan.

## 1. Prepare

1. Work in a worktree off the latest default branch. For a large repo, give one session
   the scan in section 2 and another the states in section 3, both read-only.
2. Read what is already decided: the repo's docs, the issues and the issue-tracker project
   about this work, project memories, open PRs, and `~/.agentfleet/heal/<owner>/<repo>.md`
   from an earlier run. Start with what that run did not cover and what changed since.
3. Start the unbroken suite in the background with its timings, on a scratch database and
   with variables inherited from other sessions cleared. Read code while it runs.
4. Check what runs the tests and lint before a merge, and whether the lint command fails
   or only rewrites files. If nothing runs them, every gap in the tests costs more.

## 2. Scan

1. **Two answers to one question.** Find two functions or two surfaces that decide the same
   thing (is this message still deliverable, is this file valid). Give both the same input
   and compare. Tools that find copied code rarely find these.
2. **An error handled by hand in many places.** List the places, then trigger it everywhere
   else.
3. **What can break unnoticed.** List every command, option, route, tool, job, hook and
   button, and compare the list with what the tests really call. Break about 20 unrelated
   ones at once, in a scratch copy, and run the suite once. Put back the ones it caught and
   run again until it is green: what is still broken has no test.
4. **Stand-ins.** For each fake program or service in the tests, check that it refuses what
   the real one refuses, passes on what the real one passes on, and does things in the same
   order.
5. **Written rules nothing enforces.** For each rule in the docs that agents read, name the
   lint, type, import rule or test that could enforce it, with a message that says how to
   fix the problem. Delete docs that restate the code. Keep the rules that need judgment.
6. **Files every change touches,** from git history (`git log -L`, files that change
   together). Length alone is not a finding.

## 3. Find the hidden states

Most records with a status, a flag or a date that expires have states and moves nobody
wrote down.

1. **List them:** every record or process with states, the fields that hold the state,
   everything that writes them, and who triggers each write (a person, a job, a webhook, a
   model). Take the five or so with the most writers, or with moves that are hard to undo.
2. **Make a table for each,** before reading further: from, trigger, guard as written, what
   it writes, and whether the check and the write happen under one lock. Mark each rule
   *stated* (a doc, check or test says so) or *inferred* (you think so).
3. **Read the table for gaps.** Two moves that should share a guard and don't. A check made
   before the lock and not repeated. A state with no way out. A combination of values the
   code has no name for. This finds most of the bugs.
4. **Build a model of the two or three with several writers.** `search_states.py`, next to
   this file, tries every order of events and prints the shortest path to a broken rule. Its
   first lines say how to write a model; copy it beside yours. Keep the fields as the code stores them, split a read from
   its write where the code does, and add late events, a date passing and a failure between
   two writes. Then remove one guard: a model that cannot fail has checked nothing.
5. **Drive each bad path through the API, tool, command or page.** The model checks the
   model, not the code. Drop what the code prevents, and write down what prevented it. An
   inferred rule is a question for the user, not a bug.

## 4. Rank and report

- At most 12 findings, ranked by what each costs a user or the next change. For each: who
  is hurt, the steps in plain words, where, the proof, the smallest fix, its size, and
  whether it has happened or only could. Say how close together two requests must land.
- Try a short fix before recommending it.
- Mark a finding whose fix touches an open PR's files as waiting for it.
- List what you dropped and why, what you did not cover, and the questions for the user.
- Write `~/.agentfleet/heal/<owner>/<repo>.md` as findings are proved, with the proofs in a
  folder beside it. Put the ranked list on an artifact page.

Then ask the user which to fix, and wait.

## 5. Fix the picks

- One PR per cause, small enough to read in one sitting, with its proof as the failing test.
- Wrong results first, then the checks that run before a merge, then missing tests, then
  structure. Move code only just before a feature that needs it, with no behavior change.
- When a rule can be enforced, the PR adds the check with the fix.
- If nothing runs the suite on a PR, run all of it once on the finished branch and say so.

## 6. Leave it better

- A fact about the repo goes in its docs. A lesson for every repo goes to `/academy`.
- Update `<repo>.md`: fixed, declined and why, not covered, and the commit scanned, so the
  next run reports only what is new.

## False leads

- Code that looks alike but gives the same result.
- Races found by reading alone, and dead-code tools on code a framework calls.
- Complexity scores, line coverage and counts of "fix" in titles. Use them to choose where
  to look, never as proof.
- Your own proof. Read what it printed, and check that its input is one the real program
  sends.
