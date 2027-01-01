---
name: prune-tests
description: Delete unit tests that would not catch a real bug the E2E/flow suite misses. Proves each verdict by breaking the code and seeing which tests notice, with parallel subagents writing the breaks and one background queue running them. Use when asked to cut low-signal, tautological or redundant tests.
---

# Prune tests

The question for every non-E2E test: **is there a real bug this test catches that
the E2E suite does not?** Answer it by breaking the code, not by reading the test.

## 1. Baseline (you, the lead)

1. Work in a worktree off `develop` (built-in worktree tool).
2. Find the E2E/flow tests: tests that drive a surface a real caller uses (HTTP
   endpoint, admin form, MCP tool, browser, or a script run as a subprocess the way
   its real caller runs it). A test that reaches the surface through a shared
   helper (`form_post`, a client wrapper) counts. Everything else is a candidate. Make this split
   again for every prune: an old one misses tests added since.
   List your split and ask once before going further. If most tests are E2E, offer a
   second pass, in its own PR, for E2E tests that repeat each other: they become the
   candidates, except any that a delete in the first pass relies on.
3. Count the candidates. Over about 1,000, offer to do one area per PR as well as
   all at once, with a rough time and usage cost for each. For areas, agree on the order
   once, then start the next as soon as a PR is up, without waiting for the merge, and
   say in each report which areas are left. Put the deletes of a PR that isn't merged in
   the next queue's `ignore_tests`. Before deleting, also run `check` on each earlier queue
   folder with its deletes and the new ones in one file: an earlier delete may rely on a
   test you are about to delete. A full pass on 4,000
   tests took about nine hours and ran into the usage limit.
4. Run the whole suite with `--durations=30`. Record the counts, the time, and
   which failures are environmental (a missing system binary) and pass in CI. If
   fixed per-test costs dominate (an engine or server built per test, a serial
   run), fixing those is its own PR; offer it first. It doesn't replace the prune:
   a useless test goes even if it is fast. A time saved on your machine is a guess
   until CI shows it.
5. **Build an E2E coverage map once,** at the commit the queue will use:
   `COVERAGE_FILE=<scratchpad>/flow.coverage pytest <E2E files> --cov=<src>
   --cov-context=test --cov-report=`. The queue uses it to run only the E2E tests
   that execute a changed line. Coverage doesn't trace subprocesses, so list the
   E2E tests that call scripts as subprocesses for the subagents.
6. **Set up the queue** (section 2) and list every candidate, one test id per line, in
   a file. `run_mutations.py plan <queue> <file>` compares them with the verdicts saved
   by earlier prunes of this repo:
   - The test, the code it guards and the flow tests that run it are all unchanged:
     it stays, and nobody reads it again.
   - Something changed, but its saved break still applies: the break is queued again,
     with no subagent. `start` the queue, `wait <queue> saved` in the background, then
     run `plan` again. The test stays if it is still the only one that notices.
   - Anything else, new tests included, is in `<queue>/judge.txt`.
7. Group the tests in `judge.txt` by the source module they exercise: **at most 5
   groups.** Start the queue, then fan out. These are the only tests to judge or delete.

## 2. The queue

`run_mutations.py`, next to this file, is the only thing that edits code. It makes
its own worktrees, runs every break in the background, limits each run's time and
puts the code back. It keeps going if a subagent or your session dies, and needs no
network once it has started. Don't write another runner; if it can't do something,
fix it here.

Create `<scratchpad>/queue/breaks/` and `<scratchpad>/queue/queue.json`:

| Key | Meaning |
|---|---|
| `repo`, `commit` | the repo's path, and the commit to test. A queue stays on the commit it first ran on; for another commit, use a new queue folder |
| `command` | the test command from inside a worktree, such as `[".venv/bin/python", "-m", "pytest"]`. Never `uv run --with`: it needs the network on every run. For pytest, install `pytest-timeout` in `setup` and add `--timeout=30` (more if a normal test takes longer), so one hanging test fails instead of using up the run. A hang counts as noticing the break only if the broken rule causes it |
| `setup` | shell command run once per worktree, such as `uv sync --frozen` |
| `env` | variables for each run. `{worker}` becomes the worker's number and `{queue}` a name unique to this queue, for tests that need their own database (`prune_{queue}_{worker}`). `SENTRY_DSN` is already blank; blank any other error reporter here, or the broken code reports to the real one |
| `coverage`, `flow_tests` | the map's path, and the list of E2E test ids |
| `ignore_tests` | tests to leave out, such as flaky ones. A flow or `also_run` test that fails on unbroken code is spotted without being listed |
| `workers` | worktrees to use, 5 by default |
| `time_limit_seconds` | limit for one run, 300 by default. Raise it if the E2E tests behind one line take longer |
| `runner`, `folder` | `"vitest"` for UI tests, and the folder to run them from, such as `ui`. There is no map for these: name the E2E tests in `also_run` |

- `run_mutations.py start <queue>` starts it, or restarts it where it stopped.
- `status` shows what is done and left. `wait <queue> g<N>` returns when a group's
  breaks all have results; run it in the background.
- `check <queue> <file>` takes the list of tests to delete, one id per line (a
  test, class or file), and fails if a break would be noticed by no test that stays.
- `save <queue> <file>` takes the same list and saves the verdicts for the next prune,
  in `~/.agentfleet/prune-tests/<owner>/<repo>/verdicts.json`, or under `prune-tests/local/`
  for a repo with no remote. With a `folder` setting, the file is in that folder's own
  subfolder.
- `clean` stops it and removes its worktrees. Results stay.

Try one break you know the answer to before fanning out. All queues on the machine
share one limit of half its cores, so a second prune slows both down but overloads
nothing.

## 3. Fan out

Launch one subagent per group, all in one message. Give each its test files, the
source modules, the queue folder, the subprocess E2E list, the instructions below,
and a results path, `<scratchpad>/results/g<N>.md`. They read code in your worktree
and edit nothing in it.

- Subagents never start subagents or forks, and never run tests themselves: every
  run goes through the queue.
- No polling or wait loops, only the queue's `wait`.

**If an agent dies** (network drop, usage limit), its breaks still run. Resume it, or
launch a fresh one pointed at its breaks, its queue results and its results file.

### Instructions for each subagent

First read all your tests and write all your breaks, then wait for the results once,
so the queue is never idle while you read.

For each candidate test:

1. **Reading checks first** (no run needed). Delete if any is true:
   - The expected values are literals copied from the code under test.
   - It asserts state the code under test wrote, and no other part of the system
     reads that state. If a later step reads it, treat the state as a contract and
     break the code instead.
   - It asserts logging, a metric call, a default value, an import, or that a
     function was called. Not when people rely on the line or number: an audit record,
     a log support searches, a metric behind an alert. Break that instead.
   - It tests code nothing calls. Mark it; the lead searches the app, docs, scripts and
     skills, then deletes the code with the test.
   - It guards a decision rather than a behavior: a removed check stays absent,
     a list stays as written. That is review's job.
   - It tests a data migration that has already run in every environment. Mark
     it, and the lead confirms it ran (the prod `django_migrations` row, or ask)
     before deleting.
2. **Write a break.** The smallest edit that breaks the behavior **the test's name
   claims**: flip a condition, drop a `not`, return early, change a default. A
   generic condition flip that ignores the claim is weaker evidence; mark the row if
   you used one. Append one JSON line to `<queue>/breaks/g<N>.jsonl`:

   `{"id": "g1-a1", "path": "app/x.py", "old": "if seats < 1:", "new": "if False:",
   "tests": ["tests/test_x.py::test_name"], "also_run": []}`

   - `path` is relative to the repo, and `old` must occur exactly once in that file. Start each `id` with your group, and use a new one for every retry.
   - `tests`: only candidates whose name claims exactly this behavior, by function, never
     a whole file. Passing on another test's break says nothing.
   - `also_run`: tests the map can't pick. These are the subprocess E2E tests that
     reach this code, and the kept test when you suspect a repeat.
   - `skip`: tests or files already marked for deletion, so they never count as the ones that
     catch it.
3. **Read the verdict** in `<queue>/results/g<N>.jsonl`:
   - `misses_break`: the test passed on broken code. Check that the edit really
     breaks the claim, then delete.
   - `caught_elsewhere`: a test in `caught_by` failed too. Check that its message
     shows it failed for the same reason, then compare the two tests (step 4)
     before deleting. A snapshot that one command rewrites isn't enough to delete a test
     of what someone or an agent may do.
   - `only_here`: no test outside `tests` noticed. If several in `tests` failed, keep the
     clearest and compare the others with it (step 4). Otherwise keep it, write one sentence on the user-visible
     bug it catches, and report it as an E2E gap. If `warning` says the map can't
     name every test, retry with likely E2E tests in `also_run`.
   - `unclear`: `problem` says why. Fix the edit and retry. If it stays unclear (the
     edit changes nothing, or the test can't run here), the verdict is unsure, and
     unsure tests stay. If the run hit the time limit, retry with one test per break.
4. **Before deleting on `caught_elsewhere`, compare the test with the one that caught
   the break,** whether that is an E2E test or a kept unit test. List what this test
   covers that the other doesn't: another input, class, suffix, person, org or field.
   If there is nothing, delete. If there is something, break exactly that, once per
   difference, with the other test in `also_run`. Delete only if every such break is
   caught too. A break in code both share proves nothing.
   - The other test tries a token on one relay class, and this one on another: remove
     the check from this one's class only.
   - The other test covers "no org", and this one "a different org": make the code
     accept any org.
5. A test of a security check (escaping, secret masking, auth, path handling) is
   deleted only on `caught_elsewhere`. Not reaching E2E is a reason to keep it.
6. Append each row to your results file as you go, so a restart loses nothing.
7. Don't delete anything yourself. When done, the row count must equal the number
   of tests you were given.

## 4. Subagent output

One row per test:

| test (file::name) | verdict (delete/keep/unsure) | reason | break ids and what each changed |

Plus a list of E2E gaps: user-visible bugs that only a unit test caught. End with
`rows: N, collected: M`.

## 5. Apply and verify (you)

1. Check every results file is complete (`rows == collected`). Rerun any group that
   isn't.
2. Read the delete rows before applying them. You may override a verdict, and every
   override goes in the PR body with its reason.
   Then put every test you'll delete in one file and run `run_mutations.py check`.
   Two tests can each be caught by the other, in different groups, so keep one test
   for each break it names, or give the reason nobody would see that bug in the PR
   body. It also lists tests no break covers: each must be a
   delete from the reading checks, not a mistyped id. It refuses a test that `plan`
   kept or left waiting for its saved break, since nobody judged it this time.
   Then one reviewer subagent reads every test on the list next to the one that caught
   its break, and queues a break for anything only the deleted one covers. Take what it
   finds off the list and run `check` again, since its breaks count too.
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
6. Run the folders you changed: green apart from the baseline's environmental failures.
   CI runs the full suite; where the repo has none, run it here. Tell the user to merge
   only once it is green: deleting tests changes which ones share a worker, and can expose
   one that depends on the order.
7. Compare the test names before and after: exactly the tests on the list are gone.
8. Commit, run `/review`, and raise the PR against `develop`. Step 2 already compared
   the deleted tests, so the review doesn't repeat that. The body gives counts before and after,
   deletions by reason, overrides, the unsure tests left in, and the E2E gaps by
   area, so they can become flow tests. List each deleted test next to the one that
   covers it. If that is too long for the body, publish the tables as an artifact and
   link it, but don't ask the user to share it.
9. Run `run_mutations.py save` with the final list of deletes. The next prune skips what is still true.
10. Clean up: `run_mutations.py clean <queue>`, and stop any shell or database the
   prune left running.

Don't write new tests in this pass. Once the PRs are up, offer to fill the gaps in
a separate one: extend an existing test where one comes close, and show that each
gap's break now fails it.
