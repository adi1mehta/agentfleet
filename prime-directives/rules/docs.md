---
paths:
  - "**/docs/**"
  - "**/*.md"
---
# Writing docs

A repo's `docs/` holds what the code cannot say by itself: the decisions, the
boundaries, the vocabulary and the maps no single file states. A new doc is added to
the index in the repo's agent instructions and in `README.md`.

- **Sentence case headings, and the heading states the finding.** "A subscription
  entitles nobody on its own", not "Subscriptions". The body proves the heading. A
  feature or design doc's title says what the feature is; its sections state
  findings.
- **Third person,** except a doc whose reader is an end user or an integrator, which
  is second person.
- **A table for anything enumerable,** and backticks on every flag, path, status and
  error string.
- **End with something to do:** the command to run, the checklist after an upgrade,
  or the test file that pins the behavior. Don't end on prose.
- **Never transcribe a computed number or restate a list the code owns.** A figure
  that rots on the next commit is a test instead.
- **Before deleting a doc,** move every still-true fact only it holds into a doc
  that stays, in the same PR.
