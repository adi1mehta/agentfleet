# Working on agentfleet

- **The main checkout is live.** `setup` links every session's instructions, skills and hooks to this checkout, so edit in a worktree; a change goes live when `main` is pulled here, and a change to `bridge/` once `agentfleet bridge restart` runs after that.
- **No names in the repo.** The directives use neutral examples; a real repo, teammate, customer or PR number goes in the captain's log (`~/.agentfleet/captains-log.md`).
- **Try `setup` on a scratch home,** never your own: `HOME=<scratch dir> ./setup --host claude`.
- **Docs:** `docs/architecture.md` (how the pieces fit) and `docs/bridge.md` (what the bridge shows and what clears it) describe what the code does now; the PR that changes the behavior updates them. A feature's spec is a flow map artifact, not a file here: mark its paths built as they land.
- **Tests:** `uvx --with playwright --with pytest-cov --with pyflakes pytest tests -q` runs the flow tests; each one drives a hook, a skill's script, the bridge or its page the way Claude Code or you do. Without `playwright` the page tests are skipped, and without `pytest-cov` the prune-tests ones. The page tests run in Playwright's headless Chromium, so no browser window or Dock icon opens; `uvx --with playwright playwright install --only-shell chromium` fetches it, once and again whenever a newer Playwright asks for its own.
