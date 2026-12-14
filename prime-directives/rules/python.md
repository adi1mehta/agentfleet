---
paths:
  - "**/*.py"
---
# Python

- **Don't `log.error(...)` and `raise` for the same failure;** both reach Sentry.
  Raise with the context in the message. `log.error` is for a failure we handle and
  continue past; `log.warning` goes to SigNoz. Pass `exc_info=e`.
- **Imports at the top of the file,** except to break a real circular import.
- **String discriminators are `TextChoices`,** not module constants. No re-exports:
  update the importers.
