const REFRESH_MS = 2000;
const STATES = {
  hailing: { group: "Hailing you", summary: count => `${count} hailing` },
  docking: { group: "Asking to dock", summary: count => `${count} to dock` },
  reporting: { group: "Report in", summary: count => `${count} ${count === 1 ? "report" : "reports"} in` },
  underway: { group: "Under way", summary: count => `${count} under way` },
  standing_by: { group: "Standing by" },
};
const TEXT_TAGS = [
  "p", "br", "hr", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "li", "strong", "em", "del", "code", "pre", "blockquote", "a",
  "table", "thead", "tbody", "tr", "th", "td",
];
const drafts = {};
const sentKeys = new Set();
const notices = {};
const seenReports = {};
let paired = false;
let ships = [];
let openSession = null;
let channel = null;
let loadingFrom = null;
let fleetShown = "";
let waitingShown = "";

const findElement = id => document.getElementById(id);

function makeElement(tag, attrs = {}, parent) {
  const element = document.createElement(tag);
  for (const [name, value] of Object.entries(attrs)) {
    if (name === "text") element.textContent = value; else element.setAttribute(name, value);
  }
  if (parent) parent.appendChild(element);
  return element;
}

function makeButton(text, onClick, className, parent) {
  const button = makeElement("button", { type: "button", text, class: className }, parent);
  button.addEventListener("click", onClick);
  return button;
}

function describeAge(seconds) {
  if (!seconds) return "";
  const age = Date.now() / 1000 - seconds;
  if (age < 60) return "now";
  if (age < 3600) return `${Math.floor(age / 60)}m`;
  if (age < 86400) return `${Math.floor(age / 3600)}h`;
  return `${Math.floor(age / 86400)}d`;
}

// With no tokenizer for HTML, marked shows it as text.
marked.use({ breaks: true, tokenizer: { html() {}, tag() {} }, renderer: { checkbox: ({ checked }) => checked ? "\u2611 " : "\u2610 " } });

function formatText(text) {
  let html;
  try {
    html = marked.parse(text);
  } catch {
    return document.createTextNode(text);
  }
  const fragment = DOMPurify.sanitize(html, {
    ALLOWED_TAGS: TEXT_TAGS, ALLOWED_ATTR: ["href", "start"], ADD_URI_SAFE_ATTR: ["start"], ALLOWED_URI_REGEXP: /^https?:\/\//i,
    RETURN_DOM_FRAGMENT: true,
  });
  for (const link of fragment.querySelectorAll("a[href]")) {
    Object.assign(link, { target: "_blank", rel: "noopener noreferrer", title: link.href });
  }
  return fragment;
}

// Requests

async function callBridge(path, body) {
  const headers = { "X-Bridge-Key": localStorage.getItem("bridgeKey") || "", "Content-Type": "application/json" };
  try {
    const response = await fetch(path, body === undefined ? { headers } : { method: "POST", headers, body: JSON.stringify(body) });
    findElement("trouble").textContent = "";
    return response;
  } catch (error) {
    findElement("trouble").textContent = "The bridge isn't answering. Start it again with python3 bridge/serve.py.";
    throw error;
  }
}

async function pairBrowser() {
  const code = new URLSearchParams(location.hash.slice(1)).get("pair");
  if (!code) return;
  history.replaceState(null, "", location.pathname);
  const response = await callBridge("/api/pair", { code });
  if (response.ok) localStorage.setItem("bridgeKey", (await response.json()).key);
}

async function sendAnswer(hail, answer) {
  const { key } = hail.request;
  sentKeys.add(key);
  drawWaitingCards();
  const response = await callBridge(`/api/answers/${key}`, answer).catch(() => null);
  if (!response?.ok) {
    sentKeys.delete(key);
    notices[hail.id] = !response ? "Your answer didn't reach the bridge. Send it again."
      : response.status === 409 ? "This was already answered, or the ship stopped waiting for it."
      : "The bridge refused that answer.";
    drawWaitingCards();
  }
  refreshBridge();
}

async function dismissEntry(id) {
  await callBridge(`/api/entries/${id}/resolve`, {});
  refreshBridge();
}

// Fleet list

function drawShipMark(parent) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const hull = document.createElementNS("http://www.w3.org/2000/svg", "path");
  svg.setAttribute("viewBox", "0 0 40 20");
  svg.setAttribute("class", "ship-mark");
  svg.setAttribute("aria-hidden", "true");
  hull.setAttribute("d", "M3 10L14 5L31 7L38 10L31 13L14 15Z M12 6L8 2M12 14L8 18");
  svg.appendChild(hull);
  parent.appendChild(svg);
}

function drawFleet() {
  const rows = ships.map(ship => [ship.session_id, ship.name, ship.repo, ship.state, describeAge(ship.since), ship.line]);
  const shown = JSON.stringify([rows, openSession]);
  if (shown === fleetShown) return;
  fleetShown = shown;
  const focused = document.activeElement?.dataset?.session;
  const list = findElement("fleet");
  list.replaceChildren();
  if (!ships.length) makeElement("p", { class: "hint", text: "No ships yet. Start a Claude Code session and it shows here." }, list);
  for (const [state, { group }] of Object.entries(STATES)) {
    const members = ships.filter(ship => ship.state === state);
    if (members.length) makeElement("h2", { text: group }, list);
    for (const ship of members) {
      const row = makeElement("button", {
        type: "button", class: "row", style: `--state: var(--${state})`, "data-session": ship.session_id, "aria-current": ship.session_id === openSession,
      }, list);
      drawShipMark(row);
      const heading = makeElement("div", { class: "row-name", title: `${ship.name} at ${ship.repo}` }, row);
      makeElement("b", { text: ship.name }, heading);
      makeElement("span", { text: `at ${ship.repo}` }, heading);
      makeElement("time", { text: describeAge(ship.since) }, row);
      if (ship.line) makeElement("small", { text: ship.line, title: ship.line }, row);
      row.addEventListener("click", () => openShip(ship.session_id));
      if (focused === ship.session_id) row.focus();
    }
  }
}

function drawSummary() {
  const counts = Object.entries(STATES).map(([state, { summary }]) => [summary, ships.filter(ship => ship.state === state).length]);
  findElement("summary").textContent = counts.filter(([summary, count]) => summary && count).map(([summary, count]) => summary(count)).join(" · ");
  const hailing = ships.filter(ship => ship.state === "hailing").length;
  document.title = hailing ? `(${hailing}) Bridge` : "Bridge";
}

const findOpenShip = () => ships.find(ship => ship.session_id === openSession);

function openShip(session) {
  if (session === openSession) return;
  const left = findOpenShip();
  if (left?.report?.unread && seenReports[left.session_id] === left.report.id) {
    callBridge(`/api/ships/${left.session_id}/read?through=${left.report.id}`, {}).then(refreshBridge);
  }
  openSession = session;
  channel = loadingFrom = null;
  waitingShown = "";
  findElement("messages").replaceChildren();
  findElement("waiting").replaceChildren();
  drawFleet();
  drawChannelHeading();
  refreshChannel();
}

// Channel

function drawChannelHeading() {
  const ship = findOpenShip();
  const heading = findElement("ship-name");
  heading.hidden = !ship;
  if (ship) {
    heading.textContent = ship.name;
    makeElement("span", { text: ` at ${ship.repo} · ${STATES[ship.state].group}` }, heading);
  }
  const notice = findElement("notice");
  notice.textContent = !paired
    ? "To read a ship's conversation and answer it here, open the link the bridge printed when you started it. Each link works once."
    : openSession ? "This ship left. Pick another one to open its channel." : "Pick a ship to open its channel.";
  notice.hidden = paired && Boolean(ship);
  findElement("scroll").hidden = !paired || !ship;
}

function drawMessage(message) {
  const element = makeElement("div", { class: message.kind, "data-offset": message.offset });
  if (message.at) element.title = new Date(message.at).toLocaleString();
  if (message.kind === "reply" || message.kind === "note") {
    element.classList.add("said");
    element.appendChild(formatText(message.text));
  } else if (message.kind === "steps") {
    element.textContent = `${message.count} ${message.count === 1 ? "step" : "steps"}`;
  } else if (message.kind === "answer") {
    makeElement("b", { text: message.question }, element);
    element.append(message.text);
  } else {
    element.textContent = message.text;
  }
  return element;
}

const checkAtEnd = scroll => scroll.scrollHeight - scroll.scrollTop - scroll.clientHeight < 60;

function scrollToLatest(scroll) {
  scroll.scrollTop = scroll.scrollHeight;
  const latest = findElement("messages").lastElementChild;
  // A finished reply taller than the pane opens at its first line.
  if (latest?.matches(".reply") && latest.offsetTop - scroll.offsetTop < scroll.scrollTop) scroll.scrollTop = latest.offsetTop - scroll.offsetTop - 16;
}

function checkReplyInView(scroll) {
  const latest = [...document.querySelectorAll("#messages .reply")].at(-1);
  return latest && latest.offsetTop - scroll.offsetTop + 24 < scroll.scrollTop + scroll.clientHeight;
}

async function refreshChannel() {
  const session = openSession;
  if (!paired || !findOpenShip()) return;
  const known = channel;
  const response = await callBridge(`/api/ships/${session}/messages${known ? `?after=${known.resume}` : ""}`);
  if (!response.ok || session !== openSession || known !== channel) return;
  const page = await response.json();
  if (session !== openSession || known !== channel) return;
  const list = findElement("messages"), scroll = findElement("scroll");
  const atEnd = checkAtEnd(scroll);
  const continues = known && page.start === known.resume;
  const replaced = continues ? known.messages.filter(message => message.offset >= page.start) : [];
  const changed = !continues || JSON.stringify(replaced) !== JSON.stringify(page.messages);
  if (changed) {
    for (const element of [...list.children]) {
      if (!continues || Number(element.dataset.offset) >= page.start) element.remove();
    }
    list.append(...page.messages.map(drawMessage));
  }
  channel = {
    start: continues ? known.start : page.start, resume: page.resume,
    messages: [...(continues ? known.messages.filter(message => message.offset < page.start) : []), ...page.messages],
  };
  drawWaitingCards();
  if (!continues || (atEnd && changed)) scrollToLatest(scroll);
  else if (atEnd) scroll.scrollTop = scroll.scrollHeight;
  const report = findOpenShip()?.report;
  if (report && document.visibilityState === "visible" && checkReplyInView(scroll)) seenReports[session] = report.id;
  if (!continues) loadEarlierMessages();
}

async function loadEarlierMessages() {
  const scroll = findElement("scroll");
  const session = openSession, before = channel?.start;
  if (!before || loadingFrom === before || scroll.scrollTop > 300) return;
  loadingFrom = before;
  const response = await callBridge(`/api/ships/${session}/messages?before=${before}`).catch(() => null);
  const page = response?.ok && await response.json();
  loadingFrom = null;
  if (!page || session !== openSession || channel?.start !== before) return;
  const height = scroll.scrollHeight;
  findElement("messages").prepend(...page.messages.map(drawMessage));
  scroll.scrollTop += scroll.scrollHeight - height;
  channel = { ...channel, start: page.start, messages: [...page.messages, ...channel.messages] };
  loadEarlierMessages();
}

// What waits on you

function drawWaitingCards() {
  const ship = findOpenShip();
  if (!ship || !paired) return;
  const shown = JSON.stringify([ship.session_id, ship.state, ship.report?.id, ship.hails, ship.pull_requests, notices, [...sentKeys]]);
  if (shown === waitingShown) return;
  waitingShown = shown;
  const focused = document.activeElement?.dataset?.field;
  const caret = document.activeElement?.selectionStart;
  const box = findElement("waiting");
  box.replaceChildren();
  for (const hail of ship.hails) drawHail(box, hail);
  for (const pullRequest of ship.pull_requests) drawPullRequest(box, pullRequest);
  const field = focused && box.querySelector(`[data-field="${CSS.escape(focused)}"]`);
  if (field) {
    field.focus();
    field.setSelectionRange?.(caret, caret);
  }
}

function drawPullRequest(box, pullRequest) {
  const card = makeElement("div", { class: "waiting", style: "--state: var(--docking)" }, box);
  const number = pullRequest.url.split("/").pop();
  makeElement("p", { text: `PR ${number}${pullRequest.text ? `: ${pullRequest.text}` : ""}` }, card);
  const actions = makeElement("div", { class: "actions" }, card);
  if (pullRequest.url.startsWith("https://github.com/")) {
    makeElement("a", { href: pullRequest.url, target: "_blank", rel: "noopener", text: "Open on GitHub" }, actions);
  }
  makeButton("Dismiss", () => dismissEntry(pullRequest.id), "quiet", actions).title = "Take it off the bridge. The pull request stays open.";
}

function drawHail(box, hail) {
  const card = makeElement("div", { class: "waiting", style: "--state: var(--hailing)" }, box);
  const actions = makeElement("div", { class: "actions" });
  if (hail.request && sentKeys.has(hail.request.key)) {
    makeElement("p", { class: "hint", text: "Sent. Waiting for the ship to take your answer." }, card);
    return;
  }
  if (hail.request && hail.kind === "picker") drawPicker(card, actions, hail);
  else if (hail.request) drawPermission(card, actions, hail);
  else if (hail.kind === "question") {
    if (findOpenShip().report?.created_at > hail.created_at) card.appendChild(formatText(hail.text));
    makeElement("p", { text: "This ship ended a turn on a question. Answer it in the terminal." }, card);
  }
  else {
    for (const item of hail.options || [{ question: hail.text, options: [] }]) {
      makeElement("p", { class: "question", text: item.question }, card);
      for (const label of item.options) makeElement("p", { text: label }, card);
    }
    makeElement("p", { class: "hint", text: "Answer it in the terminal: the ship isn't waiting on the bridge for this one." }, card);
  }
  if (notices[hail.id]) makeElement("p", { class: "hint", text: notices[hail.id] }, card);
  makeButton("Dismiss", () => dismissEntry(hail.id), "quiet", actions).title = "Take it off the bridge. It stays open in the terminal.";
  card.appendChild(actions);
}

function drawPermission(card, actions, hail) {
  const { tool_name: tool, tool_input: input } = hail.request;
  makeElement("p", { class: "question", text: `Allow ${tool}?` }, card);
  if (input.description) makeElement("p", { text: String(input.description) }, card);
  const { command, description, ...settings } = input;
  const detail = tool === "Bash" && typeof command === "string"
    ? command + (Object.keys(settings).length ? `\n${JSON.stringify(settings, null, 2)}` : "")
    : JSON.stringify(input, null, 2);
  makeElement("pre", { class: "request", text: detail }, card);
  makeButton("Allow", () => sendAnswer(hail, { behavior: "allow" }), "primary", actions);
  makeButton("Deny", () => sendAnswer(hail, { behavior: "deny" }), "", actions);
}

function composeAnswers(hail) {
  const answers = {};
  for (const item of hail.request.tool_input.questions || []) {
    const { chosen, typed } = drafts[hail.request.key][item.question];
    const own = typed.trim();
    const answer = item.multiSelect ? [...chosen, own].filter(Boolean).join(", ") : own || chosen[0];
    if (!answer) return null;
    answers[item.question] = answer;
  }
  return answers;
}

function drawPicker(card, actions, hail) {
  const draft = drafts[hail.request.key] ||= {};
  const sendAnswers = () => { if (composeAnswers(hail)) sendAnswer(hail, { answers: composeAnswers(hail) }); };
  const send = makeButton("Send", sendAnswers, "primary", actions);
  for (const item of hail.request.tool_input.questions || []) {
    const state = draft[item.question] ||= { chosen: [], typed: "" };
    makeElement("p", { class: "question", text: item.question + (item.multiSelect ? " (pick any)" : "") }, card);
    const options = (item.options || []).map(option => {
      const button = makeButton(option.label, () => {
        const chosen = state.chosen.includes(option.label);
        if (item.multiSelect) state.chosen = chosen ? state.chosen.filter(label => label !== option.label) : [...state.chosen, option.label];
        else state.chosen = chosen ? [] : [option.label];
        updatePicker();
      }, "option", card);
      button.dataset.field = `${hail.id} ${item.question} ${option.label}`;
      if (option.description) makeElement("small", { text: option.description }, button);
      return [option.label, button];
    });
    const typed = makeElement("textarea", {
      class: "typed", rows: 1, "aria-label": `Your own answer: ${item.question}`, "data-field": `${hail.id} ${item.question}`,
      placeholder: item.multiSelect ? "Add your own answer, or a question" : "Or type your own answer, or a question",
    }, card);
    typed.value = state.typed;
    const updatePicker = () => {
      state.typed = typed.value;
      for (const [label, button] of options) button.setAttribute("aria-pressed", state.chosen.includes(label) && (item.multiSelect || !state.typed.trim()));
      send.disabled = !composeAnswers(hail);
    };
    typed.addEventListener("input", updatePicker);
    typed.addEventListener("keydown", event => {
      if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
        event.preventDefault();
        sendAnswers();
      }
    });
    draft[item.question].update = updatePicker;
  }
  Object.values(draft).forEach(state => state.update());
}

// Refresh

async function refreshBridge() {
  ({ paired, ships } = await (await callBridge("/api/fleet")).json());
  if (!openSession && ships.length) openShip(ships[0].session_id);
  drawFleet();
  drawSummary();
  drawChannelHeading();
  await refreshChannel();
}

async function refreshForever() {
  try {
    await refreshBridge();
  } finally {
    setTimeout(refreshForever, REFRESH_MS);
  }
}

findElement("scroll").addEventListener("scroll", loadEarlierMessages);
window.addEventListener("hashchange", pairBrowser);
pairBrowser().finally(refreshForever);
