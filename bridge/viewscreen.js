const NEWEST_PAGES = 2;
const PULL_REQUEST_STATES = [
  [({ failed }) => failed.length, "bad", ({ failed }) => `${failed.length} ${failed.length === 1 ? "check" : "checks"} failed`],
  [({ conflicts }) => conflicts, "bad", () => "Has conflicts"],
  [({ running }) => running, "wait", () => "Checks running"],
  [({ draft }) => draft, "plain", () => "Draft"],
  [({ ready }) => ready, "good", () => "Ready to merge"],
  [() => true, "plain", () => "Ready for review"],
];

const findReaderSession = () => view.talking || view.open?.session_id || view.session;

/** How a pull request stands, once GitHub has answered about it. */
function drawPullRequestState({ options: details }, parent, describe = label => label) {
  if (!details) return;
  const [, tone, write] = PULL_REQUEST_STATES.find(([check]) => check(details));
  makeElement("span", { class: `pr-state ${tone}`, text: describe(write(details)) }, parent);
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
    makeElement("div", { class: "said" }, block).appendChild(formatText(word.text));
  }
  if (details?.body) makeElement("div", { class: "said" }, parent).appendChild(formatText(details.body));
}

// Above a message: what its ship made

function showPullRequest(pullRequest) {
  if (matchMedia("(max-width: 900px)").matches) {
    openMessage(pullRequest);
    return;
  }
  view.screen = view.screen === pullRequest.id ? null : pullRequest.id;
  findElement("viewscreen").scrollTop = 0;
  drawBridge();
}

function drawShipLinks(box, pullRequests, pages) {
  for (const pullRequest of pullRequests) {
    const link = makeButton(undefined, () => showPullRequest(pullRequest), {
      class: "ship-link", "aria-pressed": String(view.screen === pullRequest.id), title: pullRequest.title, "data-field": `link ${pullRequest.id}`,
    }, box);
    makeElement("span", { class: "icon dock", "aria-hidden": "true" }, link);
    makeElement("b", { text: `PR ${pullRequest.url.split("/").pop()}` }, link);
    drawPullRequestState(pullRequest, link);
  }
  const showAll = view.allPagesOf === findReaderSession();
  for (const { url, title } of showAll ? pages : pages.slice(0, NEWEST_PAGES)) {
    const link = makeElement("a", { class: "ship-link", href: url, target: "_blank", rel: "noopener", title, "data-field": `page ${url}` }, box);
    makeElement("span", { class: "icon page", "aria-hidden": "true" }, link);
    makeElement("b", { text: title }, link);
    makeElement("span", { text: "↗", "aria-hidden": "true" }, link);
  }
  const more = pages.length - NEWEST_PAGES;
  if (more > 0) {
    makeButton(showAll ? "Fewer pages" : `+${more} ${more === 1 ? "page" : "pages"}`, () => {
      view.allPagesOf = showAll ? null : findReaderSession();
      drawBridge();
    }, { class: "more-pages", "data-field": "more-pages" }, box);
  }
}

// In the map's place: one of those pull requests

function drawScreen(screen, pullRequest) {
  const bar = makeElement("div", { class: "screen-bar" }, screen);
  makeElement("h2", { text: pullRequest.title }, bar);
  drawGitHubLink(pullRequest, bar);
  makeButton("×", () => {
    view.screen = null;
    drawBridge();
    findElement("ship-links").querySelector(`[data-field="link ${pullRequest.id}"]`)?.focus();
  }, { "aria-label": "Close", "data-field": "close-screen" }, bar);
  drawPullRequestDetails(pullRequest, makeElement("div", { class: "message" }, screen));
}

function drawViewscreen() {
  const session = findReaderSession(), openCard = view.talking ? null : view.open?.id;
  if (view.allPagesOf !== session) view.allPagesOf = null;
  const pullRequests = listShipMessages(session).filter(({ id, kind }) => kind === "pr" && id !== openCard);
  const pullRequest = pullRequests.find(({ id }) => id === view.screen);
  if (!pullRequest) view.screen = null;
  // Any local process can write the fleet log, so a page's title links only to where Claude's pages are.
  const pages = (findShip(session)?.pages || []).filter(({ url }) => url.startsWith("https://claude.ai/"));
  redrawElement("ship-links", [view.screen, view.allPagesOf === session, pullRequests, pages], box => drawShipLinks(box, pullRequests, pages));
  document.querySelector("main").toggleAttribute("data-screen", Boolean(pullRequest));
  findElement("viewscreen").hidden = !pullRequest;
  redrawElement("viewscreen", pullRequest, screen => pullRequest && drawScreen(screen, pullRequest));
}
