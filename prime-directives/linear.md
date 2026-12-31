# Linear

- **An issue's title says what we want,** the change or the end state, not the
  problem.
- **"File it" means create the Linear issue and stop.** Don't investigate or
  implement it unless I ask.
- **Statuses:** PR open is In Review, merged to `develop` is Dev Done, live in prod
  is Done. An issue we decided not to do is Canceled, not Not Planned; one whose
  work shipped elsewhere is Done. A `Resolves ENG-123` line in the PR body moves the
  status on merge; where the repo's GitHub isn't connected to Linear, set it
  by hand. A project is Waiting while we plan and In Progress once building starts.
- **Re-fetch an issue right before you update it** (I tick its checkboxes), prefer
  `append` to an anchored `patch`, and check `updatedAt` moved. A patch's lines are
  copied from `RetrieveEntities` with `mode: "rich"`, `<issue>` tags included.
- **Link PRs in full** (`[api#1693](https://github.com/…/pull/1693)`): Linear
  links a bare `#1693` to whichever connected repo has that number.
- **Findings go on the issue as they come up;** chat is lost. Update an existing
  issue rather than open a new one, and rewrite the part of the description a
  decision changed rather than leave the correction three comments down. A decision
  the issue's title doesn't cover gets its own issue; a plan is a comment.
- **A project is a unit of work a person would name** ("Security holes", "Usage
  billing"), not one issue promoted to a project. It's done when its issues are.
  Never add to a completed project; ask which parent to use rather than pile onto
  one I'm closing. An issue goes in an open project about it; when none fits,
  it goes to Triage with no project and I place it (fail: a one-issue project made
  to hold it). A new issue in a project starts in Not Planned.
- **Each team speaks for itself.** An issue in one team doesn't name, link or copy
  another team's projects or issues; write it in that team's own terms.
- **A release checklist is its own Linear issue,** one per release, that a teammate can
  run from the first line to the last on their own laptop. Before handing it over, walk
  through it as that person.
  - One checkbox per action, in the order it happens. What goes together sits together,
    and a merge or deploy another step waits for is its own line.
  - Each secret, env var, admin row and command is in the step that uses it, with its
    exact value, where you read it and what I should see. No section of secrets at the
    top, no "see the doc".
  - Dev and prod are separate lists. Prod is one release PR per repo, so its steps don't
    name the PRs merged to dev.
  - Two or three lines of introduction; background goes on the design issue.
  - Once someone is running it, fix only the wrong step, then check the others for the
    same mistake. It stays In Progress until prod is done, and anything moved out of the
    release is struck from it. A Sentry watch reports only what the release caused.
  - Fail: "you have a section on secrets at the start, which refers to step 5".
- **A project worked across several sessions runs from a runbook** (the `runbook`
  skill). Standalone issues and ad-hoc tasks don't need one.
