# Working on agentfleet

- **The main checkout is live.** `setup` links every session's instructions, skills and hooks to this checkout, so edit in a worktree; a change goes live when `main` is pulled here.
- **No names in the repo.** The directives use neutral examples; a real repo, teammate, customer or PR number goes in the captain's log (`~/.agentfleet/captains-log.md`).
- **Try `setup` on a scratch home,** never your own: `HOME=<scratch dir> ./setup --host claude`.
- **Docs:** `docs/flow-map.html` is the design and flow map for the bridge, published as an artifact; republish it after any change it covers.
- **Tests:** `uvx pytest tests -q` runs the flow tests; each one drives a hook or the bridge the way Claude Code or your browser does.
