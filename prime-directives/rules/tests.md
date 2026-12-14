---
paths:
  - "**/tests/**"
  - "**/test_*.py"
  - "**/*_test.py"
  - "**/conftest.py"
  - "**/*.test.*"
  - "**/*.spec.*"
---
# Writing and judging tests

- **Two checks before any assertion.** (1) Are the expected values copied from the
  file under test, or read back from a row a migration, seed command, fixture or
  factory wrote? Then it asserts the code equals itself; assert what that state lets
  a caller do. (2) Could it pass with the feature broken? Then it tests nothing.
  Don't test logging, defaults, imports, or that a function was called.
- **Answer (2) by breaking the code, not by reading the test,** for every test you
  add and any you judge: flip the default, invert the comparison, drop the `not`.
  Still green means it covers nothing. Going red proves little alone, since
  tautologies die too; read a survivor before calling it a gap, as some breaks
  change nothing. Commit first: break scripts restore files from HEAD.
- **Testing a part in isolation:** first write down every way it could fail, then
  one test per failure mode; the list goes in the PR body.
- **Check entry points, not line coverage:** every endpoint or tool a real caller
  uses has a test. A second page that only reuses a helper already tested through a
  real caller needs none.
- **Fixtures look like real data:** a missing optional field, a legacy row holding a
  column default, a nested directory. Don't hardcode names that live in data (seat
  codes, plan names).
- **Name test files and tests by what they cover,** not the change that prompted
  them.
- **Keep a test for the behavior it checks.** "Guards against someone changing
  this", "regression guard" and "locks in the decision" are review's job. An
  assertion that needs a comment to justify it is weak. "No test, and here is why"
  is a complete answer.
