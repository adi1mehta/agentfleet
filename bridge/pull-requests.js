const NEWEST_PAGES = 2;
const PULL_REQUEST_STATES = [
  [({ failed }) => failed.length, "bad", ({ failed }) => `${failed.length} ${failed.length === 1 ? "check" : "checks"} failed`],
  [({ conflicts }) => conflicts, "bad", () => "Has conflicts"],
  [({ running }) => running, "wait", () => "Checks running"],
  [({ draft }) => draft, "plain", () => "Draft"],
  [({ ready }) => ready, "good", () => "Ready to merge"],
  [() => true, "plain", () => "Ready for review"],
];

const findReaderSession = () => view.talking || view.open?.session_id;
// Those not on the list yet still show above their ship's messages: their Review line isn't filled in, or their ship's turn goes on.
const listPullRequests = () => [...fleet.messages.filter(({ kind }) => kind === "pr"), ...fleet.step_pull_requests, ...fleet.unlisted_pull_requests].sort((a, b) => a.id - b.id);

const listStepPullRequests = step => listPullRequests().filter(({ id }) => step.pull_requests.some(listed => listed.id === id));

function describePullRequestState(details) {
  const [, tone, write] = PULL_REQUEST_STATES.find(([check]) => check(details));
  return { tone, label: write(details) };
}

/** How a pull request stands, once GitHub has answered about it. */
function drawPullRequestState({ options: details }, parent, describe = label => label) {
  if (!details) return;
  const { tone, label } = describePullRequestState(details);
  makeElement("span", { class: `pr-state ${tone}`, text: describe(label) }, parent);
}

/** What the bridge did about failing checks, a conflict or comments: sent the ship back to fix them, or stopped. */
function describeFixes({ options: details, checks_told: told, conflict_told: conflictTold, comments_held: commentsHeld, fixes_used: fixesUsed }) {
  const sent = (details?.failed?.length && details.head === told) || (details?.conflicts && conflictTold);
  return [commentsHeld && "New comments not sent to the ship", fixesUsed ? "Still failing after 3 fixes" : sent && "Sent to the ship"].filter(Boolean);
}

function drawFixState(pullRequest, parent) {
  for (const text of describeFixes(pullRequest)) makeElement("span", { class: "pr-fix", text }, parent);
}

/** How a pull request stands beside its link in a step that lists it; one still open is a button to its card. */
function drawListedState({ id, outcome }, parent) {
  const pullRequest = listPullRequests().find(each => each.id === id);
  parent.append(" ");
  if (!pullRequest) return void (outcome && makeElement("span", { class: "pr-state plain", text: outcome === "merged" ? "Merged" : "Closed" }, parent));
  const button = makeButton(undefined, () => openMessage(pullRequest), { class: "listed-state", title: pullRequest.title, "data-field": `listed ${id}` }, parent);
  drawPullRequestState(pullRequest, button);
  drawFixState(pullRequest, button);
  if (!button.childElementCount) button.textContent = "Open its card";
  button.ariaLabel = `${pullRequest.title}: ${[...button.childNodes].map(({ textContent }) => textContent).join(", ")}`;
}

/** What a step shows of the pull requests it lists, to draw it again when one changes. */
function describeListedStates(step) {
  const open = listStepPullRequests(step).map(pullRequest => [pullRequest.id, pullRequest.title, pullRequest.options && describePullRequestState(pullRequest.options).label, describeFixes(pullRequest)]);
  return [step.pull_requests, open];
}

function drawGitHubLink({ url }, parent, attrs) {
  return url.startsWith("https://github.com/") && makeElement("a", { href: url, target: "_blank", rel: "noopener", text: "Open on GitHub", ...attrs }, parent);
}

function drawPullRequestDetails(pullRequest, parent) {
  const { options: details, words } = pullRequest;
  if (details) {
    const { failed, passed, running, conflicts, draft } = details, facts = makeElement("div", { class: "pr-facts" }, parent);
    drawPullRequestState(pullRequest, facts, label => failed.length ? `${label}: ${failed.join(", ")}` : label);
    if (draft && (failed.length || conflicts || running)) makeElement("span", { text: "Draft" }, facts);
    if (passed && !failed.length && !running) makeElement("span", { text: `${passed} ${passed === 1 ? "check" : "checks"} passed` }, facts);
    makeElement("span", { text: `+${details.additions.toLocaleString("en-US")} −${details.deletions.toLocaleString("en-US")} in ${details.files} ${details.files === 1 ? "file" : "files"}` }, facts);
  }
  for (const word of words) {
    const block = makeElement("section", { class: "word" }, parent), heading = makeElement("h3", { text: `${word.ship} said, ` }, block);
    makeAge(word.created_at, heading, { "data-past": "" });
    makeElement("div", { class: "said", "data-fold": `word ${pullRequest.id} ${word.session_id}` }, block).appendChild(formatText(word.text));
  }
}

// Above a message: what its ship made, each opening in a new tab

function drawShipLinks(box, pullRequests, pages, owner) {
  for (const pullRequest of pullRequests.filter(({ url }) => url.startsWith("https://github.com/"))) {
    const link = makeElement("a", { class: "ship-link", href: pullRequest.url, target: "_blank", rel: "noopener", title: pullRequest.title, "data-field": `link ${pullRequest.id}` }, box);
    makeElement("span", { class: "icon dock", "aria-hidden": "true" }, link);
    makeElement("b", { text: `PR ${pullRequest.url.split("/").pop()}` }, link);
    drawPullRequestState(pullRequest, link);
    makeElement("span", { text: "↗", "aria-hidden": "true" }, link);
  }
  const showAll = view.allPagesOf === owner;
  for (const { url, title } of showAll ? pages : pages.slice(0, NEWEST_PAGES)) {
    const link = makeElement("a", { class: "ship-link", href: url, target: "_blank", rel: "noopener", title, "data-field": `page ${url}` }, box);
    makeElement("span", { class: "icon page", "aria-hidden": "true" }, link);
    makeElement("b", { text: title }, link);
    makeElement("span", { text: "↗", "aria-hidden": "true" }, link);
  }
  const more = pages.length - NEWEST_PAGES;
  if (more > 0) {
    makeButton(showAll ? "Fewer pages" : `+${more} ${more === 1 ? "page" : "pages"}`, () => {
      view.allPagesOf = showAll ? null : owner;
      drawBridge();
    }, { class: "more-pages", "data-field": "more-pages" }, box);
  }
}

function drawLinks() {
  const session = findReaderSession(), card = view.talking ? null : view.open;
  // A step that lists pull requests says how each stands, so they get no links above it.
  const inCard = [card?.id, ...(card?.pull_requests || []).map(({ id }) => id)];
  // A mission's Briefing page has the pages of all its ships, newest first.
  const entry = view.day ? null : findShownMission(), owner = session || entry?.key;
  if (view.allPagesOf !== owner) view.allPagesOf = null;
  const pullRequests = session ? listPullRequests().filter(({ id, session_id: ship }) => ship === session && !inCard.includes(id)) : [];
  const shipPages = (session ? [session] : entry?.ships || []).flatMap(ship => findShip(ship)?.pages || []).sort((a, b) => b.updated_at - a.updated_at);
  // Any local process can write the fleet log, so a page's title links only to where Claude's pages are.
  const pages = shipPages.filter(({ url }, index) => url.startsWith("https://claude.ai/") && shipPages.findIndex(page => page.url === url) === index);
  redrawElement("ship-links", [owner, view.allPagesOf === owner, pullRequests, pages], box => drawShipLinks(box, pullRequests, pages, owner));
}
