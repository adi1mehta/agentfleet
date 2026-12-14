---
paths:
  - "**/*.py"
  - "**/*.ts"
  - "**/*.tsx"
  - "**/*.js"
  - "**/*.jsx"
  - "**/*.sh"
  - "**/*.sql"
  - "**/*.yaml"
  - "**/*.yml"
  - "**/*.toml"
  - "**/*.md"
---
# Comments and naming

## Comments

- **Default to none.** A short comment explains a non-obvious *why*, warns about a
  constraint not visible locally, marks a section, or flags a TODO. The same goes
  for docstrings, help text, admin descriptions and config files; no docstring on a
  function under ten lines or on a test. Added comment and docstring lines stay
  under 15% of added code lines.
- **Describe the current state** in code, comments and docs: no "used to",
  migration story, PR, review round or issue id. History goes in the commit, the PR,
  or a changelog if the repo keeps one.

## Naming

New or renamed functions, constants, fields, tools, flags and headings:

- **A verb and a noun, saying what it does:** `get_controls_for_policy`,
  `validate_answerable_fields`. The noun is a noun: `append_omitted_fields`, not
  `append_not_stated`.
- **No sentence names** like `_report_holders_a_write_left_uncovered` or
  `what_the_record_cannot_answer`. If it doesn't fit in three or four words, you
  don't yet know what it does.
- **The name matches what it does:** a function raising
  `InsufficientSeatsPurchased` isn't `_refuse_if_seats_held`.
- **Fix a bad name when you touch it,** rather than filing an issue.
