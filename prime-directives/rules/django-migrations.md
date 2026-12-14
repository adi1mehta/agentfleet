---
paths:
  - "**/migrations/**"
  - "**/models.py"
  - "**/models/**"
---
# Django models and migrations

- **Generate migrations with `makemigrations`, not by hand,** after pulling
  `develop` so you don't clash with one that just merged. One file per PR unless a
  `RunPython` needs its own; to fold several, roll back, delete them and regenerate.
- **Run every migration forward and back** on a local database before asking me to
  merge.
- **Moving a table:** create the new one and copy the rows through the ORM on
  historical models, with fresh ids matched by a natural key, never copied primary
  keys. That release switches every reader and writer; a later one only deletes.
  Never `SeparateDatabaseAndState`.
- **Removing a column or table:** drop it in the PR that removes its last reader;
  old pods erroring during the rollout is fine.
- **A data backfill is one management command,** never a `RunPython` migration or
  both; when new pods need the rows, the deploy's migrate step runs it.
- **Model mutation methods take a batch** (one lock, one save); locks and
  invariants live on the model, never in a serializer.
- **`help_text` is one short sentence or nothing;** changing it generates a
  migration.
- **New validation on a new column must accept legacy rows holding its default.**
