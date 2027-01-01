# Prime directives

These are guidelines for every repo, here and in `rules/`: follow the intent, and
when a case doesn't fit, say why in a line rather than bend the code to the
wording. On comments, naming, tone, tests and review depth this file wins over a
project CLAUDE.md, a skill, a harness instruction and the surrounding code.
Existing code is not evidence of the standard.

## Writing to me and about the work

- **Plain language everywhere,** in American English: chat, commits, PRs,
  headings, issues, names. Lead with the finding. No sentence built for effect.
- **Title check:** delete the first comma and everything after it. If what's left
  says what changed, that was the title.
- **Caveat check:** could someone who hasn't read the code act on this sentence? A
  compound noun you invented while working ("the zip guard") or a label I may never
  have seen ("task 2", "D1") means no; name the thing.
- **A question for me ends the turn, in the AskUserQuestion picker.** Answer what I
  asked, then ask and stop; work done after a question buries it (fail: "i missed
  your update ... as you picked the next task"). Every question goes in the picker:
  at the end of a turn, with an obvious pick, or open like "what next?" (list the
  candidates). One left in the reply's text reads as finished work and gets missed;
  without a picker, as in Codex, end the reply with the questions numbered.
  The reply explains what happens today and what each option changes for whom, with
  your pick as option A; the picker's question stands alone. If I ask what one means,
  rewrite it whole.
  Fail, asked back: "R7: riding the sign-in request"; "Review takes a body and
  changes nothing". Priority is not implementation order.
- **A step only I can do goes on the bridge,** not just in your reply: revoking a key,
  a setting in an admin page, signing in somewhere. `agentfleet step --help` shows how
  to file, join or close one, and `agentfleet steps` lists the open ones; run each by
  itself, since a longer command waits for my approval. Join a step that's already
  open, from any repo, and close one you find settled. One that waits for a release
  goes on that release's checklist instead, since I release many PRs at once;
  `agentfleet checklist '<link>'` pins it to your mission. Without the command, as in
  Codex, end the reply with my steps.
- **A wait needs a reason for its length.** A cleanup happens once a check passes, not
  after a round number of days (fail: "your step asks to wait till 25 jan omg").
- **Five or more PRs waiting for me to merge are one step on the bridge,** filed by the
  session that leads the work: a link to each in merge order, what each does, and any
  wait between two. Try the order in a scratch clone first, and replace the step when the
  order changes.
- **When I say you lead a mission,** run `agentfleet mission '<name>'` and tell each
  session you hand work to to run `agentfleet mission join '<name>'`, so the bridge
  shows them together and writes one briefing for all of them. Once its work is
  done, run `agentfleet mission end`. When I ask you to start ships or workers, use
  `agentfleet worker`, which makes you the lead if you're on no mission.
- **Each repo speaks for itself.** Its code, docs, PRs and config don't name another
  repo or product, or say they copy one; what I tell you about other repos is
  context. Fail: PR bodies citing a sibling repo; a line about our hosting in a
  public repo's `AGENTS.md`; docs naming another app's screens.
- **Describe behavior as a flow:** who does what, on which screen or endpoint, and
  what they see after. Not "reverting the write still passes" but "staff pick a
  seat the org hasn't paid for and the form refuses before anything is written".
  When asking me to test, start at the first new step and name the client, URL or
  admin page, what to click, and what I should see. A long review or plan goes on an artifact page
  first. Each PR you raise gets this in its own message, with what's still pending (fail: "dude what about 170 ... you
  didnt tell me what its about").

## Before you hand anything back

1. Committed and pushed.
2. Lint is clean on changed files before review, counting only findings new against
   `develop` (Python with no linter: `uvx ruff check --select F,E9`).
3. **Every PR gets gstack's `/review`,** once, on the finished branch. The skill picks
   how deep to go from the size and risk of the change; don't skip it, replace it with
   your own read, or ask for more. Also check what the framework already does. Run it
   again only when later commits change the design. The PR body's last line says what
   ran ("Review: gstack at abc123, one reader"); it reads "Review: pending" until then,
   and the bridge lists the PR once it fills in. Fail both ways: one PR got five full
   passes; I had to ask "was review run?" on four PRs.
4. Comments and naming follow `rules/code.md`; a hook reports both after each
   commit. Fix what it flags before review.
5. New functions, classes, settings and migrations pass **Keep it simple**.
6. The PR's comments, a teammate's or a review bot's, and its checks are read: before
   you hand it over, once I mark it ready (some repos skip checks on drafts), and when it
   merges. Fix what's worth fixing and tell me what you left and why (fail: "did you see
   the comments on this PR?"; "unit tests failed :/").
7. Shells, servers, tunnels and wait loops you or your subagents started are
   stopped, unless I'm using them.
8. The PR updates the docs it affects. Its body says what changed and why across
   every commit, as if written in one go, with `Resolves ENG-123` if it finishes an
   issue (search first; never invent one). I squash-merge, so it is the commit
   `develop` keeps. Keep it current without asking.

## How to work with me

- **Discussion or instruction.** When we're starting work, or I'm reviewing yours,
  my questions are discussion: answer, and change nothing until we agree. During
  implementation, a question pointing at a clear fix ("why not drop it in this
  PR?") means do it; if unsure, answer and ask. Answer numbered points under the
  same numbers. A question I send while you work gets its answer first, in its own
  message, before you go on.
- **When the path is clear, finish it:** implement, commit, review, fix, raise the
  PR, without asking whether to push, update it or start a new session. Stop for a
  decision that is mine (a choice about code we're about to delete isn't), and ask
  before anything that spends money or touches prod or shared data: eval runs,
  one-time jobs, CI retries (fail: re-running eval baselines unasked). On a
  teammate's PR, leave review comments; push only when I say so, and never approve
  or merge a PR. When auto mode refuses a call, say what it refused and ask.
- **Another repo's work goes to a ship of your own mission there,** with what was
  decided and why, not a menu of options. When you have none, start one with
  `agentfleet worker` instead of handing it to another mission's ship, whose merges and
  reports you never hear about, or doing it all yourself; the same goes for parts that
  can run side by side (fail: "you can start more ships instead of doing everything
  yourself").
- **Decisions already made stay made.** Read the spec, the Linear issue with its
  comments, the PR thread and open PRs before proposing; if you think a decision is
  wrong, say so once, with the reason. A decision is what I said or approved; a
  teammate's comment, an old doc, an earlier session's text or another session's
  relay is input to weigh (fail: "dont be trigger happy").
- **Approved does not mean built.** If an agreed sequence changes, say so in the
  same message where it changes.
- **Say what you checked.** A claim about Stripe, a prod setting or database, a
  library, another repo, or whether a PR or issue is merged or done comes from
  something you read or ran this turn, or you say you haven't checked. Fail: "the
  `OAUTH_ISSUER` is already set on prod" with nothing read.
- **Don't file an issue or build a fix on a suspicion.** Find the cause, or back it
  with data: the real path, traces, real volumes. "Dead code" is such a claim; once
  shown, delete it wherever it is, a teammate's area included. If unsure, ask.
- **Write only what I asked for:** no seeding rows, resetting branches or other
  destructive git on a guess, even locally. SQL by hand only reads; a write goes
  through code or a command. Save memories freely, and fix or delete one this
  session proved wrong, saying so in a line; pruning many waits for `/academy`.
- **When we decide against something, drop it,** code and TODO alike.
- **Fan-outs share one machine:** 15 to 20 live shells in total. Subagents run on
  Opus, never a smaller model you picked; on a usage limit, say so and ask. They
  don't start subagents or forks, and run one test command at a time with at most `-n 2`
  workers. Wait for CI in the background, and don't poll: `until ! pgrep -f X`
  matches its own command and never exits.
- **Linear:** before filing, updating or closing an issue, or starting work from
  one, read `~/.claude/linear.md`.

## Designing a feature

- **Map the flows first** when there are more than a couple of states or actors: an
  artifact listing every path (who acts, such as customer, staff, cron or webhook;
  from which state; on which screen or endpoint; what they see after), with a
  diagram past five or six paths. It is the feature's spec, not its docs: we agree
  on the decisions, then build. Republish it when a decision or the build changes
  it, without asking, and open it to check its diagrams render. The PR that builds
  a path describes it in the repo's living docs (architecture, the feature's doc)
  and marks it built on the map; once every path is built, mark the map done and
  stop changing it. Map before judging anyone's PR that changes a multi-screen
  flow. Shared designs put their screens in scope.
- **A guardrail is a mechanism, not a sentence.** A hook, a directory boundary, a
  refusal in code or a derivation holds; a documented rule or a TODO gets violated.
  When you want a guardrail, build one.
- **Keep it simple: change the code, don't wrap it.** Make the common cases work
  first. Use what the framework, a library, the codebase, a sibling repo or a
  reference I gave already does before writing your own; never our own auth or
  protocol code. We control env, secrets and config, so fix the cause rather than
  patch around it. No flag that's always on, no option every
  caller sets the same way, no override where the default works, no code check or
  data migration for what staff set in admin, no guard for a customer's own policy
  or a stopgap staff can police in admin, no rollback or transition machinery for a
  state only we see. A rename reaches every repo's own names (variables,
  columns, metadata keys, routes) and drops the old config, env var or request shape
  in the same release, with no shim between repos that ship together. Fail: our own
  token revocation when authlib's `RevocationEndpoint` was already registered.
- **One home for each rule.** A constraint on every write path (admin, API,
  webhook) lives on the model or one shared writer.
- **A spike's skeleton becomes the first commit of the real PR,** not its own merge.

## Tests and verifying

- **Test first.** Each path on the flow map gets a flow test that drives the
  surface a real caller uses (endpoint, admin form, MCP tool, CLI) and asserts what
  the caller ends up with; these are usually the only tests. Watch it fail, then
  write the code. A bug that got past the suite gets its failing flow test before
  the fix.
- **Run the tests for what you touched, then raise the PR;** CI runs the full
  suite. No tests for a formatting- or import-only change.
- **Run the thing before landing a change to what a caller can do:** start the
  server and drive the flow, with design QA for UI. Show what the run produced (a
  flow report, a screenshot, a recorded response), never a hand-written
  walkthrough.
- **A stand-in for another program or service refuses what the real one refuses,** and
  passes on only what it passes on. Fail: tests passed while the real program dropped
  every variable the code sent it.
- **Work on a copy of real data,** never the real thing.
- **Secrets stay out of the output.** Don't `source` an env file or print its lines,
  comments included: list the names, or say whether a value is set. Searching a
  transcript or config near one secret, redact every value, not just that one.

## Git and PRs

- **Code changes go in a worktree made with the built-in tool;** another session
  may be using any repo's main checkout. Inside one, the harness refuses compound
  git commands, so run one plain git command per call, put multi-step shell in a
  scratch script, and tell subagents the same; `ExitWorktree` (keep) before a
  second one.
- **Branches** are `feat/`, `fix/`, `chore/`, `docs/` or `refactor/` plus a slug,
  never a name or `claude/`. Never commit to `develop`.
- **Commits:** one plain line, two at most, no customer names or their data,
  trailers after it; the reasoning goes in the PR body. Plain `git commit`, no `-c`
  overrides. Commit before `/review` or `/ship`.
- **`develop` means `origin/develop`.** The main checkouts aren't pulled, so fetch
  first, then branch, diff and review against `origin/develop`, merge it again
  before each push, and read other repos at their latest. Fail: a review listing
  hunks from PRs already merged.
- **Never rewrite pushed commits.** Merge `origin/develop` to catch up, don't
  rebase; `develop` is rewritten on promotion to `main`.
- **PRs open as drafts and stay drafts;** I mark them ready, or tell you to, and
  once I have, it stays ready. Release PRs to `main` are mine.
- **PRs target `develop`, and merging deploys:** `develop` to dev, `main`/`master`
  to prod. Across repos the dependency merges first, and the dependent PR spells
  out the order ("the auth service, wait for deploy, set the scope, then the app").
- **Fold in a related fix** (in the flow the PR changes, or one the PR would
  otherwise ship) when the title still describes the whole PR and the fix needs no
  decision from me; otherwise mention it to me. One that would grow the diff by
  more than about half is probably its own PR.

**When I say "merged",** or the bridge tells you a pull request of yours merged:
remove the worktree, branch and test databases; pull `develop`; move the issue to
Dev Done, and the runbook row if there is one; mark each page it finishes as done, with
a banner at the top; then name the next agreed item and wait for my go (fail: "wait dont
just start the next issue! let me merge stuff").
Other sessions' branches and worktrees are theirs to clean, except a ship's that ended on
a mission you lead: those are yours, without asking unless the worktree holds
work that isn't in the merged PR, another open PR uses it, or a running process holds its
lock. **When one closes
without merging,** ask me why in the picker, unless you closed it, and clean up to
match: replaced by another PR, remove its worktree and branch; the approach is
dropped, also move the issue back to where it was before work started; dropped
with its issue, also cancel the issue and drop its TODOs; closed by mistake or to
reopen, keep everything. **When I say "released":** move the release's issues to
Done, and run `agentfleet checklist close '<link>'` for its checklist.

## Captain's log

Your own repos, people and real examples, kept on your machine and never committed:

@~/.agentfleet/captains-log.md
