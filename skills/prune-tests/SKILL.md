---
name: prune-tests
description: Delete unit tests that would not catch a real bug the E2E/flow suite misses. Proves each verdict by breaking the code and seeing which tests notice, fanned out across parallel subagents in separate worktrees. Use when asked to cut low-signal, tautological or redundant tests.
---

# Prune tests

The question for every non-E2E test: **is there a real bug this test catches that
the E2E suite does not?** Answer it by breaking the code, not by reading the test.

## 1. Baseline (you, the lead)

1. Work in a worktree off `develop` (built-in worktree tool).
2. Find the E2E/flow tests: tests that drive a surface a real caller uses (HTTP
   endpoint, admin form, MCP tool, browser, or a script run as a subprocess the way
   its real caller runs it). A test that reaches the surface through a shared
   helper (`form_post`, a client wrapper) counts. Everything else is a candidate.
   List your split and ask once before going further.
3. Count the candidates. Over about 1,000, offer to do one area per PR as well as
   all at once, with a rough time and usage cost for each. A full pass on 4,000
   tests took about nine hours and ran into the usage limit.
4. Run the whole suite with `--durations=30`. Record the counts, the time, and
   which failures are environmental (a missing system binary) and pass in CI. If
   fixed per-test costs dominate (an engine or server built per test, a serial
   run), fixing those is the first PR; offer it before pruning, which may then not
   be needed.
5. **Build an E2E coverage map once,** so no subagent runs the full E2E suite per
   mutation. Run the E2E suite with per-test coverage contexts
   (`pytest --cov=<src> --cov-context=test`), and write a helper that takes
   `file line[,line]` and runs only the E2E tests that execute those lines. If none
   do, the helper reports green without running anything, except for module-level
   lines: they run at import with no test context, so warn instead. Coverage doesn't trace
   subprocesses, so list the E2E tests that call scripts as subprocesses; they
   always run for mutations in code those scripts reach.
6. Group candidates by the source module they exercise: **at most 5 groups.**

## 2. Fan out

Launch one subagent per group, all in one message, each with
`isolation: "worktree"`. Give each one its test files, the source modules, the
coverage-map helper, the subprocess E2E list, the instructions in section 3, and a
results path outside its worktree: `<scratchpad>/results/g<N>.md`. Its worktree
branches from the default branch, not `develop`: tell it to start with
`git checkout --detach origin/develop` and confirm the commit matches yours.

**Resource limits:** the subagents share one machine, and contention slowed a
full E2E run from 80 seconds to 12 minutes. So keep total live shells at 15 to 20.
- Subagents never start subagents or forks.
- One test command at a time, in the foreground, with at most `-n 2` workers.
- No polling or wait loops. A loop like `until ! pgrep -f X` matches its own
  command line and never exits.

**If an agent dies** (network drop, usage limit), resume it. If its worktree is
gone, a resumed agent can't make a new one, so launch a fresh agent in a new
worktree, pointed at its results file to pick up where it stopped. Never let two
groups mutate in the same tree.

## 3. Instructions for each subagent

Set `PYTHONDONTWRITEBYTECODE=1` and run pytest with `-p no:cacheprovider`. A stale
`.pyc` from before a revert gives a wrong verdict. Blank `SENTRY_DSN` and any other
error reporter, or the mutated code reports to the real one.

For each candidate test:

1. **Reading checks first** (no run needed). Delete if any is true:
   - The expected values are literals copied from the code under test.
   - It asserts state the code under test wrote, and no other part of the system
     reads that state. If a later step reads it, treat the state as a contract and
     run the mutation check instead.
   - It asserts logging, a metric call, a default value, an import, or that a
     function was called.
   - It guards a decision rather than a behavior: a removed check stays absent,
     a list stays as written. That is review's job.
   - It tests a data migration that has already run in every environment. Mark
     it, and the lead confirms it ran (the prod `django_migrations` row, or ask)
     before deleting.
2. **Mutation check.** Make the smallest edit that breaks the behavior **the
   test's name claims**: flip a condition, drop a `not`, return early, change a
   default. A generic condition flip that ignores the claim is weaker evidence;
   mark the row if you used one. Then run:
   - (a) the test itself, and
   - (b) the E2E tests the coverage-map helper selects for the mutated lines, plus
     the subprocess E2E tests if the mutated code is reachable from them.
3. Classify:
   - **(a) green** → the test doesn't cover what it claims. Delete.
   - **(a) red, (b) red** → E2E already catches it. Delete.
   - **(a) red, (b) green** → the test catches something E2E misses. Keep, and
     write one sentence on the user-visible bug it catches. Also report it as an
     E2E gap.
   - **Can't tell** (the mutation is equivalent to the original, or the test can't
     run here) → unsure. Unsure tests stay.
4. A test of a security check (escaping, secret masking, auth, path handling) is
   deleted only when (b) goes red. Not reaching E2E is a reason to keep it.
5. Revert with `git checkout -- <file>` before the next mutation. Use one mutation
   for several tests that claim the same behavior.
6. Append each row to your results file as you go, so a restart loses nothing.
7. Don't delete anything yourself. When done, the row count must equal the number
   of collected test functions.

## 4. Subagent output

One row per test:

| test (file::name) | verdict (delete/keep/unsure) | reason | mutation made (file:line, what) |

Plus a list of E2E gaps: user-visible bugs that only a unit test caught. End with
`rows: N, collected: M`.

## 5. Apply and verify (you)

1. Check every results file is complete (`rows == collected`). Rerun any group that
   isn't.
2. Read the delete rows before applying them. You may override a verdict, and every
   override goes in the PR body with its reason.
3. Delete the `delete` rows, then any class or file left with no tests.
4. Remove helpers and imports only the deleted tests used, with care:
   - An autouse fixture, or a fixture imported and used only as a parameter name,
     is used even though nothing calls it by name.
   - An import kept for a side effect (with a comment saying so) stays.
   - Don't run a formatter over a file that wasn't formatted before; fix only the
     lines you changed.
5. Run the repo's linter on the changed files, or
   `uvx ruff check --select F,E9` where the repo has none. Fix every finding that
   is new against `develop`. A name-matching script misses an import whose name
   also appears in a string or comment.
6. Run the full suite: green apart from the baseline's environmental failures.
7. Spot-check: re-apply three mutations behind "E2E catches it" deletes against the
   remaining suite. Each must go red. If one stays green, restore what was deleted
   for it.
8. Commit, `/review`, and raise the PR against `develop`. The body gives counts
   before and after, deletions by reason, overrides, the unsure tests left in, and
   the E2E gaps by area, so they can become flow tests. Publish the merged
   per-test tables as an artifact and link it; a scratchpad doesn't outlive the
   session.
9. Clean up: remove the agent worktrees after copying their results files, and
   stop any shell, pytest run or wait loop the fan-out left running.

Don't write new tests in this pass. Note the gaps; filling them is a separate
change.
