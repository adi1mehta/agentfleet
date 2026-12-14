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
- **Re-fetch an issue right before `save_issue`** (I tick its checkboxes), prefer
  `append` to an anchored `patch`, and check `updatedAt` moved.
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
- **A release checklist is its own Linear issue,** one per release, not a project
  document or runbook section. It leads with what a person must set by hand (admin
  rows, env vars and secrets on each environment, OAuth clients), with exact values
  and where you read each; QA checks come after. Leave out merging and deploying
  the release's PRs, and teammates' PRs riding the same promotion. Write it as one
  checkbox list in the order it's done, so steps can be ticked off; once someone is
  running it, fix only the wrong step. It stays In
  Progress until prod is done, and anything moved out of the release is struck from
  it. Each check names a screen or command that exists; a Sentry watch reports only
  what the release caused. Fail: a checklist of "deploy #688, deploy #689" that
  missed the web app's OAuth client and redirect URI.
- **A project worked across several sessions runs from a runbook** (the `runbook`
  skill). Standalone issues and ad-hoc tasks don't need one.
