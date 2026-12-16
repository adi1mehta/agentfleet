const REFRESH_MS = 2000;
const KINDS = {
  hail: { group: "Hailing you", tab: "Hails", describe: count => `${count} ${count === 1 ? "hail" : "hails"}` },
  step: { group: "Your steps", tab: "Steps", describe: count => `${count} ${count === 1 ? "step" : "steps"}` },
  dock: { group: "Asking to dock", tab: "To dock", describe: count => `${count} to dock` },
  report: { group: "Reports in", tab: "Reports", describe: count => `${count} ${count === 1 ? "report" : "reports"}` },
};
const STATES = { hailing: "Hailing you", docking: "Asking to dock", reporting: "Report in", underway: "Under way", standing_by: "Standing by" };
const view = { planet: null, session: null, tab: "all", words: "", open: null, talking: null };
const openedReports = new Map();
const shownReports = new Set();
let fleet = { paired: false, planets: [], ships: [], messages: [], orders: [] };
let clearedMessages = [];
let lastClear = null;
let shownMessage;
let refreshCount = 0;

// What the page holds

const findKind = message => ({ pr: "dock", report: "report", step: "step" })[message.kind] || "hail";
const findShip = session => fleet.ships.find(ship => ship.session_id === session);
const findRepo = message => message.repo || findShip(message.session_id)?.repo;
const listShipMessages = session => fleet.messages.filter(message => message.session_id === session);
const checkWaiting = message => !message.resolved_at && fleet.messages.some(({ id }) => id === message.id);

function countKinds(messages) {
  return Object.keys(KINDS).map(kind => [kind, messages.filter(message => findKind(message) === kind).length]).filter(([, count]) => count);
}

const describeCounts = counts => counts.map(([kind, count]) => KINDS[kind].describe(count)).join(", ");

function matchZoom(message) {
  return view.session ? message.session_id === view.session : !view.planet || findRepo(message) === view.planet;
}

function matchWords(message) {
  const ship = findShip(message.session_id);
  const details = message.kind === "step" ? Object.values(message.options) : [];
  const text = [message.title, message.text, ...details, message.url, message.ship || ship?.name, findRepo(message)].join(" ").toLowerCase();
  return view.words.toLowerCase().split(/\s+/).every(word => text.includes(word));
}

/** The rows of the list, where a ship's reports share one row until you zoom to it. */
function listRows() {
  const messages = (view.tab === "done" ? clearedMessages : fleet.messages).filter(message => matchZoom(message) && matchWords(message));
  if (view.tab === "done") return messages.map(message => ({ message, earlier: 0 }));
  const rows = [];
  for (const message of messages.filter(message => view.tab === "all" || findKind(message) === view.tab)) {
    const shared = !view.session && message.kind === "report" && rows.find(row => row.message.kind === "report" && row.message.session_id === message.session_id);
    if (shared) shared.earlier += 1;
    else rows.push({ message, earlier: 0 });
  }
  return rows;
}

// What you do

function showReport(report, shown) {
  if (!shown) {
    shownReports.delete(report.id);
    return;
  }
  shownReports.add(report.id);
  openedReports.set(report.id, report);
}

function forgetReports(ids) {
  for (const id of ids) {
    openedReports.delete(id);
    shownReports.delete(id);
  }
}

/** Marks the reports you opened as read once you go anywhere but their ship. */
function leaveShip(nextSession) {
  const left = [...openedReports.values()].filter(report => report.session_id !== nextSession);
  const read = left.filter(checkWaiting).map(report => report.id);
  forgetReports(left.map(report => report.id));
  if (!read.length) return;
  fleet.messages = fleet.messages.filter(({ id }) => !read.includes(id));
  callBridge("/api/entries/resolve", { ids: read }).finally(refreshBridge);
}

function openMessage(message) {
  leaveShip(message.session_id);
  lastClear = null;
  Object.assign(view, { open: message, talking: null });
  if (message.kind === "report" && !message.resolved_at) showReport(message, true);
  drawBridge();
  const reader = findElement("reader"), report = reader.querySelector(`[data-report="${message.id}"]`);
  if (matchMedia("(max-width: 900px)").matches) reader.scrollIntoView();
  else if (view.session && report) reader.scrollTop += report.getBoundingClientRect().top - reader.getBoundingClientRect().top;
}

function zoomTo(planet = null, session = null) {
  const { open } = view, staysInView = !view.session && open && findRepo(open) === planet;
  leaveShip(session || (staysInView ? open.session_id : null));
  startZoom(planet, session);
  Object.assign(view, { planet, session, words: "", talking: null, tab: view.tab === "done" ? "done" : "all" });
  findElement("search").value = "";
  findElement("rows").scrollTop = 0;
  if (view.open && !(matchZoom(view.open) && (view.tab === "done" || checkWaiting(view.open)))) view.open = null;
  openFirstMessage();
  drawBridge();
}

async function pickTab(tab) {
  Object.assign(view, { tab, talking: null });
  lastClear = null;
  findElement("rows").scrollTop = 0;
  if (tab === "done" || view.open?.resolved_at || (tab !== "all" && view.open && findKind(view.open) !== tab)) view.open = null;
  openFirstMessage();
  drawBridge();
  if (tab === "done") await refreshBridge();
}

/** Opens what waits first when nothing is open. A report never opens by itself, since opening it is what marks it read. */
function openFirstMessage(rows = listRows()) {
  if (view.tab !== "done") view.open ||= rows.find(({ message }) => message.kind !== "report" && checkWaiting(message))?.message || null;
}

function openNextMessage(rows) {
  const index = rows.findIndex(({ message }) => message.id === view.open.id);
  view.open = null;
  openFirstMessage([...rows.slice(index + 1), ...rows.slice(0, Math.max(index, 0))]);
}

async function changeMessages(action, ids) {
  const response = await callBridge(`/api/entries/${action}`, { ids }).catch(() => null);
  if (response && !response.ok) findElement("trouble").textContent = "The bridge refused that. Reload the page and try again.";
  return Boolean(response?.ok);
}

async function clearMessages(messages, text) {
  const ids = messages.map(({ id }) => id), rows = listRows(), { open } = view;
  if (await changeMessages("resolve", ids)) dropMessages(ids, text, rows, open);
}

async function finishStep(step) {
  const rows = listRows(), { open } = view, ship = findShip(step.session_id);
  const response = await callBridge(`/api/steps/${step.id}/done`, {}).catch(() => null);
  if (!response?.ok) {
    await refreshBridge();
    return;
  }
  const { told } = await response.json();
  dropMessages([step.id], `Done. ${told ? `${ship.name} checks it${ship.in_turn ? " once its turn ends" : ""}.` : "Nobody checks it."}`, rows, open);
}

/** Takes messages off the page at once, with a way to undo it, and opens the next one. */
function dropMessages(ids, text, rows, open) {
  lastClear = { ids, text, open };
  forgetReports(ids);
  fleet.messages = fleet.messages.filter(({ id }) => !ids.includes(id));
  if (view.open && ids.includes(view.open.id)) openNextMessage(rows);
  drawBridge();
  refreshBridge();
}

function markReportsRead(reports) {
  const sessions = new Set(reports.map(report => report.session_id));
  const from = sessions.size === 1 ? ` from ${findShip(reports[0].session_id).name}` : "";
  return clearMessages(reports, `${KINDS.report.describe(reports.length)}${from} marked read.`);
}

/** Puts messages back and opens `open` again, unless you opened something else meanwhile. */
async function restoreMessages(ids, open = null) {
  const before = view.open?.id, { tab } = view;
  forgetReports(ids);
  if (!await changeMessages("restore", ids)) return;
  lastClear = null;
  if (view.open?.id === before && view.tab === tab && (open ? matchZoom(open) : ids.includes(before))) {
    view.open = open;
    if (open?.kind === "report" && !open.resolved_at) showReport(open, true);
  }
  await refreshBridge();
}

// The list

function drawTabs(container) {
  const inZoom = fleet.messages.filter(matchZoom), counts = Object.fromEntries(countKinds(inZoom));
  const tabs = [["all", `All ${inZoom.length}`], ...Object.entries(KINDS).map(([kind, { tab }]) => [kind, `${tab} ${counts[kind] || 0}`]), ["done", "Done"]];
  for (const [tab, label] of tabs) makeButton(label, () => pickTab(tab), { "aria-pressed": String(view.tab === tab), "data-field": `tab ${tab}` }, container);
}

function drawGroup(name, kind, reports, container) {
  const group = makeElement("div", { class: "group", style: { "--kind": `var(--${kind})` } }, container);
  makeElement("h2", { text: name }, group);
  if (reports.length > 1) makeButton(`Mark all ${reports.length} read`, () => markReportsRead(reports), { "data-field": "mark-all" }, group);
}

function checkRowOpen({ message }) {
  if (message.kind !== "report" || message.resolved_at) return message.id === view.open?.id;
  return view.session ? shownReports.has(message.id) : view.open?.kind === "report" && view.open.session_id === message.session_id;
}

function drawRow({ message, earlier }, container) {
  const ship = findShip(message.session_id), repo = findRepo(message), name = message.ship || ship?.name;
  const row = makeElement("div", { class: "row", "data-open": checkRowOpen({ message }) && "" }, container);
  makeElement("span", { class: `icon ${findKind(message)}`, "aria-hidden": "true" }, row);
  const title = makeButton(undefined, () => openMessage(message), { class: "row-title", "data-field": `row ${message.id}` }, row);
  const text = makeElement("span", { class: "row-text" }, title);
  makeElement("b", { text: message.title }, text);
  if (message.preview) text.append(` ${message.preview}`);
  makeAge(message.resolved_at || message.created_at, title);
  if (view.session) return;
  const source = makeElement("div", { class: "row-source" }, row);
  if (ship) {
    const button = makeButton(undefined, () => zoomTo(repo, ship.session_id), { "aria-label": `Show only ${name}`, "data-field": `ship ${message.id}` }, source);
    drawShip(ship, button);
    button.append(name);
  } else makeElement("span", { text: `${name}, has left` }, source);
  if (!view.planet && fleet.planets.some(planet => planet.name === repo)) {
    makeButton(`at ${repo}`, () => zoomTo(repo), { "aria-label": `Show only ${repo}`, "data-field": `planet ${message.id}` }, source);
  } else if (!view.planet) makeElement("span", { text: `at ${repo}` }, source);
  if (earlier) makeElement("span", { class: "more", text: `+${earlier} earlier` }, source);
}

function describeEmptyList() {
  if (view.words) return `No message has "${view.words}".`;
  return view.tab === "done" ? "Messages you answer, read or dismiss are kept here." : "Nothing here needs you.";
}

function drawRows(container, rows) {
  if (!rows.length) makeElement("p", { class: "empty", text: describeEmptyList() }, container);
  let last = null;
  for (const row of rows) {
    const kind = view.tab === "done" ? "done" : findKind(row.message);
    if (kind === "done" && !last) drawGroup("Cleared, newest first", "muted", [], container);
    else if (kind !== last && kind !== "done") {
      const reports = kind === "report" ? fleet.messages.filter(message => message.kind === "report" && matchZoom(message) && matchWords(message)) : [];
      drawGroup(KINDS[kind].group, kind, reports, container);
    }
    last = kind;
    drawRow(row, container);
  }
}

function drawShipList(container) {
  for (const ship of fleet.ships.filter(ship => matchZoom(ship))) {
    const row = makeElement("div", { class: "row" }, container);
    drawShip(ship, row);
    const text = makeElement("div", { class: "row-text" }, row);
    makeElement("b", { text: ship.name }, text);
    text.append(` at ${ship.repo}. ${STATES[ship.state]}, `);
    makeAge(ship.since, text);
  }
}

function drawInbox() {
  findElement("controls").hidden = !fleet.paired;
  drawReturnedOrders();
  if (!fleet.paired) {
    redrawElement("rows", [view.planet, view.session, fleet.ships], drawShipList);
    return;
  }
  const search = findElement("search"), place = findShip(view.session)?.name || view.planet || "all planets";
  search.placeholder = `Search ${place}`;
  search.setAttribute("aria-label", `Search ${place}`);
  redrawElement("tabs", [view.tab, countKinds(fleet.messages.filter(matchZoom))], drawTabs);
  findElement("undo-bar").hidden = !lastClear;
  redrawElement("undo-bar", lastClear, bar => {
    if (!lastClear) return;
    const { ids, text, open } = lastClear;
    makeElement("span", { text }, bar);
    makeButton("Undo", () => restoreMessages(ids, open), { "data-field": "undo" }, bar);
  });
  const rows = listRows();
  const shown = rows.map(row => [row, checkRowOpen(row), findShip(row.message.session_id)]);
  redrawElement("rows", [view, shown, fleet.planets], container => drawRows(container, rows));
}

// The reader

function drawReaderHeading(heading) {
  const session = view.talking || view.open?.session_id, ship = findShip(session);
  if (!session) return;
  const name = ship?.name || view.open.ship || "A ship that left", repo = ship?.repo || view.open.repo;
  if (ship) {
    const button = makeButton(undefined, () => zoomTo(repo, session), { class: "ship-name", "aria-label": `Show only ${name}`, "data-field": "reader-ship" }, heading);
    drawShip(ship, button);
    button.append(name);
  } else makeElement("b", { text: name }, heading);
  if (repo) {
    const place = makeElement("span", { text: `at ${repo}, ${view.talking ? STATES[ship.state].toLowerCase() : ""}` }, heading);
    if (!view.talking) makeAge(view.open.created_at, place, { "data-past": "" });
  }
  if (view.talking) {
    makeButton("Close the conversation", closeConversation, { class: "aside", "data-field": "close-talk" }, heading);
    return;
  }
  const others = countKinds(listShipMessages(session).filter(({ id, kind }) => id !== view.open.id && !(kind === "report" && view.open.kind === "report")));
  if (ship && !view.session && others.length) {
    makeButton(`Also from this ship: ${describeCounts(others)}`, () => zoomTo(repo, session), { class: "aside", "data-field": "others" }, heading);
  }
}

function describeEmptyReader() {
  const ship = findShip(view.session), reports = fleet.messages.filter(message => message.kind === "report" && matchZoom(message)).length;
  const orders = ship?.orders ? `Your last orders: ${ship.orders}` : "";
  if (!fleet.paired) return ["Open the link the bridge printed", "It shows what each ship needs and lets you answer here. The bridge prints it when you start it, and each link works once."];
  if (!fleet.ships.length) return ["No ships yet", "Start a Claude Code session and it shows here."];
  if (view.tab === "done") return ["Pick a message to read it again", "The list holds the last ones you answered, read or dismissed."];
  if (!listRows().length && fleet.messages.some(matchZoom)) return ["Nothing to open here", "The tab or the search hides the messages waiting on you.", orders];
  if (reports) return [KINDS.report.describe(reports) + (ship ? ` from ${ship.name}` : view.planet ? ` from ${view.planet}` : ""), "Pick one in the list to read it.", orders];
  if (ship) return [`${ship.name} needs nothing from you`, orders];
  return [view.planet ? `Nothing waits on you at ${view.planet}` : "Nothing waits on you", "The next message shows up in the list."];
}

function drawEmptyReader(card) {
  const [title, ...lines] = describeEmptyReader();
  const message = makeElement("div", { class: "message" }, card);
  makeElement("h2", { text: title }, message);
  for (const text of lines.filter(Boolean)) makeElement("p", { class: "hint", text }, message);
  if (!fleet.paired || !findShip(view.session)) return;
  const actions = makeElement("div", { class: "actions" }, message);
  makeButton("Open the conversation", () => openConversation(view.session), { "data-field": "talk" }, actions);
}

function drawReader() {
  const { open, talking } = view, session = talking || open?.session_id;
  const color = talking || !open ? "line" : findKind(open);
  document.querySelector("main").toggleAttribute("data-talking", Boolean(talking));
  findElement("reader").style.setProperty("--kind", `var(--${color})`);
  findElement("card").hidden = Boolean(talking);
  findElement("scroll").hidden = !talking;
  const waiting = open && checkWaiting(open), messages = listShipMessages(session), ship = findShip(session);
  if (shownMessage !== open?.id) findElement("reader").scrollTop = 0;
  shownMessage = open?.id;
  redrawElement("reader-heading", [talking, view.session, open, ship, messages.map(({ id }) => id)], drawReaderHeading);
  drawOrders(ship || (open ? null : findShip(view.session)));
  if (talking) {
    // Both show the same unsent answers, so the card is drawn again when the conversation closes.
    delete drawn.card;
    drawWaitingHails();
    return;
  }
  pauseClicks("card", [open?.id, open?.request?.key, sentAnswers.get(open?.id)]);
  const reports = open?.kind === "report" && [messages.filter(({ kind }) => kind === "report"), [...shownReports]];
  const content = open ? [open, waiting, view.session, Boolean(ship), ship?.listening, open.kind === "pr" && ship?.state, reports, notices[open.id], sentAnswers.get(open.id)] : [describeEmptyReader(), view.session];
  redrawElement("card", content, card => open ? drawMessage(open, card) : drawEmptyReader(card));
}

// Refresh

function drawBridge() {
  const hails = countKinds(fleet.messages).find(([kind]) => kind === "hail")?.[1];
  const counts = describeCounts(countKinds(fleet.messages));
  const size = `${fleet.ships.length} ${fleet.ships.length === 1 ? "ship" : "ships"} at ${fleet.planets.length} ${fleet.planets.length === 1 ? "planet" : "planets"}.`;
  document.title = hails ? `(${hails}) Bridge` : "Bridge";
  findElement("summary").textContent = fleet.paired ? `${size} ${counts ? `Waiting on you: ${counts}.` : "Nothing waits on you."}` : size;
  drawMap();
  drawInbox();
  drawReader();
  updateAges();
}

function followFleet(rows) {
  if (view.talking && !(fleet.paired && findShip(view.talking))) view.talking = null;
  if (view.session) {
    const ship = findShip(view.session);
    Object.assign(view, ship ? { planet: ship.repo } : { session: null });
  }
  if (view.planet && !fleet.planets.some(({ name }) => name === view.planet)) view.planet = null;
  if (!fleet.paired) view.open = null;
  view.open = (view.open?.resolved_at ? clearedMessages : fleet.messages).find(({ id }) => id === view.open?.id) || view.open;
  for (const message of fleet.messages) if (openedReports.has(message.id)) openedReports.set(message.id, message);
  if (view.open && !view.open.resolved_at && sentAnswers.has(view.open.id) && !checkWaiting(view.open)) openNextMessage(rows);
  // A hail that opened by itself would hide the order box in the middle of a word.
  if (!document.activeElement?.closest("#order-box")?.querySelector("textarea")?.value) openFirstMessage();
}

async function refreshBridge() {
  const count = ++refreshCount, done = view.tab === "done";
  const [state, cleared] = await Promise.all([callBridge("/api/fleet"), done && callBridge("/api/done")]);
  const nextFleet = await state.json(), nextCleared = cleared?.ok && await cleared.json();
  if (count !== refreshCount) return;
  const rows = listRows();
  returnLostOrders(nextFleet);
  fleet = nextFleet;
  if (nextCleared) clearedMessages = nextCleared.entries;
  followFleet(rows);
  drawBridge();
  await refreshConversation();
}

async function refreshForever() {
  try {
    await refreshBridge();
  } finally {
    setTimeout(refreshForever, REFRESH_MS);
  }
}

findElement("search").addEventListener("input", event => {
  view.words = event.target.value.trim();
  drawBridge();
});
findElement("scroll").addEventListener("scroll", loadEarlierLines);
window.addEventListener("hashchange", pairBrowser);
pairBrowser().finally(refreshForever);
