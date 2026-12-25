const REFRESH_MS = 2000;
const KINDS = {
  hail: { group: "Hailing you", tab: "Hails", describe: count => `${count} ${count === 1 ? "hail" : "hails"}` },
  step: { group: "Your steps", tab: "Steps", describe: count => `${count} ${count === 1 ? "step" : "steps"}` },
  dock: { group: "Asking to dock", tab: "To dock", describe: count => `${count} to dock` },
  report: { group: "Reports in", tab: "Reports", describe: count => `${count} ${count === 1 ? "report" : "reports"}` },
};
const STATES = { hailing: "Hailing you", docking: "Asking to dock", reporting: "Report in", underway: "Under way", standing_by: "Standing by" };
const view = { planet: null, session: null, mission: null, tab: "all", words: "", open: null, talking: null, screen: null, allPagesOf: null, day: null };
const openedReports = new Map();
const shownReports = new Set();
let fleet = { paired: false, planets: [], ships: [], messages: [], orders: [], briefings: [], missions: [] };
let lastClear = null;
let shownMessage;
let refreshCount = 0;

// What the page holds

const findKind = message => ({ pr: "dock", report: "report", step: "step" })[message.kind] || "hail";
const findShip = session => fleet.ships.find(ship => ship.session_id === session);
const findRepo = message => message.repo || findShip(message.session_id)?.repo;
const findMission = id => fleet.missions.find(mission => mission.id === id);
// While a ship is on a mission, its reports share the mission's row and briefing.
const findReportGroup = session => (findShip(session)?.mission ? `mission ${findShip(session).mission}` : session);
const listGroupReports = session => fleet.messages.filter(message => message.kind === "report" && findReportGroup(message.session_id) === findReportGroup(session));
// A step belongs to every ship waiting on it, and has the machine as its place when it isn't about a repo.
const checkShipMessage = (message, session) => message.kind === "step" ? message.waiters.some(waiter => waiter.session_id === session) : message.session_id === session;
const listShipMessages = session => fleet.messages.filter(message => checkShipMessage(message, session));
const MACHINE_PLACE = "/";
const describePlace = repo => repo === MACHINE_PLACE ? "on this machine" : `at ${repo}`;
const listNames = names => new Intl.ListFormat("en", { type: "conjunction" }).format(names);
// A reply on a step goes to the ship you zoomed to if it waits on the step, else to its writer, else to any waiting ship that takes orders.
const findStepShip = step => {
  const listening = step.waiters.filter(waiter => waiter.listening);
  const ship = step.waiters.find(waiter => waiter.session_id === view.session) || listening.find(waiter => waiter.session_id === step.session_id) || listening[0];
  return ship?.session_id || step.session_id;
};
const checkWaiting = message => fleet.messages.some(({ id }) => id === message.id);

function countKinds(messages) {
  return Object.keys(KINDS).map(kind => [kind, messages.filter(message => findKind(message) === kind).length]).filter(([, count]) => count);
}

const describeCounts = counts => counts.map(([kind, count]) => KINDS[kind].describe(count)).join(", ");

function matchZoom(message) {
  if (view.mission) return Boolean(findMission(view.mission)?.ships.some(session => checkShipMessage(message, session)));
  return view.session ? checkShipMessage(message, view.session) : !view.planet || findRepo(message) === view.planet;
}

function matchWords(message) {
  const ship = findShip(message.session_id);
  const details = message.kind === "step" ? [...Object.values(message.options), ...message.waiters.map(waiter => waiter.ship)] : [message.options?.body];
  const text = [message.title, message.text, ...details, message.url, message.ship || ship?.name, findRepo(message)].join(" ").toLowerCase();
  return view.words.toLowerCase().split(/\s+/).every(word => text.includes(word));
}

/** The rows of the list, where the reports of a ship, or of the ships on a mission, share one row until you zoom to a ship. */
function listRows() {
  const messages = fleet.messages.filter(message => matchZoom(message) && matchWords(message));
  const rows = [];
  for (const message of messages.filter(message => view.tab === "all" || findKind(message) === view.tab)) {
    const group = findReportGroup(message.session_id);
    const shared = !view.session && message.kind === "report" && rows.find(row => row.message.kind === "report" && findReportGroup(row.message.session_id) === group);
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

/** Marks the reports you opened as read once you go anywhere but their ship, or their mission while it's on one. */
function leaveShip(nextGroup) {
  const left = [...openedReports.values()].filter(report => findReportGroup(report.session_id) !== nextGroup);
  const read = left.filter(checkWaiting).map(report => report.id);
  forgetReports(left.map(report => report.id));
  if (!read.length) return;
  fleet.messages = fleet.messages.filter(({ id }) => !read.includes(id));
  callBridge("/api/entries/resolve", { ids: read }).finally(refreshBridge);
}

function openMessage(message) {
  leaveShip(findReportGroup(message.session_id));
  lastClear = null;
  Object.assign(view, { open: message, talking: null, day: null });
  if (message.kind === "report") openReports(message);
  drawBridge();
  const reader = findElement("reader"), report = reader.querySelector(`[data-report="${message.id}"]`);
  if (matchMedia("(max-width: 900px)").matches) reader.scrollIntoView();
  else if (view.session && report) reader.scrollTop += report.getBoundingClientRect().top - reader.getBoundingClientRect().top;
}

/** Opens a ship's reports: the one you picked, or its briefing, which counts them all as seen and keeps them folded under it. */
function openReports(report) {
  if (view.session || !findBriefing(report.session_id)) {
    showReport(report, true);
    return;
  }
  for (const item of listGroupReports(report.session_id)) openedReports.set(item.id, item);
  refreshBriefing(report.session_id);
}

async function openDay() {
  if (view.day?.loading) return;
  leaveShip(null);
  const day = { loading: true };
  Object.assign(view, { open: null, talking: null, day });
  drawBridge();
  const response = await callBridge("/api/today", {}).catch(() => null);
  if (view.day !== day) return;
  view.day = response?.ok ? await response.json() : { error: "The bridge didn't answer", merged: [], closed: [], steps_done: [], steps_open: [] };
  drawBridge();
}

function zoomTo(planet = null, session = null, mission = null) {
  const { open } = view, staysInView = !view.session && open && findRepo(open) === planet;
  leaveShip(mission ? `mission ${mission}` : findReportGroup(session || (staysInView ? open.session_id : null)));
  if (!mission) startZoom(planet, session);
  Object.assign(view, { planet, session, mission, words: "", talking: null, tab: "all", screen: null, day: null });
  // Zoomed to a mission, the reader shows the mission, its briefing and End mission until you pick a message.
  if (mission) view.open = null;
  if (session) refreshBriefing(session);
  findElement("search").value = "";
  findElement("rows").scrollTop = 0;
  if (view.open && !(matchZoom(view.open) && checkWaiting(view.open))) view.open = null;
  openFirstMessage();
  drawBridge();
}

function pickTab(tab) {
  Object.assign(view, { tab, talking: null });
  lastClear = null;
  findElement("rows").scrollTop = 0;
  if (tab !== "all" && view.open && findKind(view.open) !== tab) view.open = null;
  openFirstMessage();
  drawBridge();
}

/** Opens what waits first when nothing is open, unless you zoomed to a mission. A report never opens by itself, since opening it is what marks it read. */
function openFirstMessage(rows = listRows()) {
  if (view.day || view.mission) return;
  view.open ||= rows.find(({ message }) => message.kind !== "report" && checkWaiting(message))?.message || null;
}

function openNextMessage(rows) {
  const index = rows.findIndex(({ message }) => message.id === view.open.id);
  view.open = null;
  openFirstMessage([...rows.slice(index + 1), ...rows.slice(0, Math.max(index, 0))]);
}

async function endMission(mission) {
  const response = await callBridge(`/api/missions/${mission.id}/end`, {}).catch(() => null);
  if (response && !response.ok && response.status !== 409) findElement("trouble").textContent = "The bridge refused that. Reload the page and try again.";
  zoomTo();
  await refreshBridge();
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
  const rows = listRows(), { open } = view;
  const response = await callBridge(`/api/steps/${step.id}/done`, {}).catch(() => null);
  if (!response?.ok) {
    await refreshBridge();
    return;
  }
  const { checked_by: ships } = await response.json();
  const busy = step.waiters.filter(waiter => ships.includes(waiter.ship)).every(waiter => findShip(waiter.session_id)?.in_turn);
  const when = busy ? (ships.length === 1 ? " once its turn ends" : " once their turns end") : "";
  dropMessages([step.id], `Done. ${ships.length ? `${listNames(ships)} ${ships.length === 1 ? "checks" : "check"} it${when}.` : "Nobody checks it."}`, rows, open);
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
async function restoreMessages(ids, open) {
  const before = view.open?.id, { tab } = view;
  forgetReports(ids);
  if (!await changeMessages("restore", ids)) return;
  lastClear = null;
  if (view.open?.id === before && view.tab === tab && open && matchZoom(open)) {
    view.open = open;
    if (open.kind === "report") showReport(open, true);
  }
  await refreshBridge();
}

// The list

function drawTabs(container) {
  const inZoom = fleet.messages.filter(matchZoom), counts = Object.fromEntries(countKinds(inZoom));
  const tabs = [["all", `All ${inZoom.length}`], ...Object.entries(KINDS).map(([kind, { tab }]) => [kind, `${tab} ${counts[kind] || 0}`])];
  for (const [tab, label] of tabs) makeButton(label, () => pickTab(tab), { "aria-pressed": String(view.tab === tab), "data-field": `tab ${tab}` }, container);
}

function drawGroup(name, kind, reports, container) {
  const group = makeElement("div", { class: "group", style: { "--kind": `var(--${kind})` } }, container);
  makeElement("h2", { text: name }, group);
  if (reports.length > 1) makeButton(`Mark all ${reports.length} read`, () => markReportsRead(reports), { "data-field": "mark-all" }, group);
}

function checkRowOpen({ message }) {
  if (message.kind !== "report") return message.id === view.open?.id;
  return view.session ? shownReports.has(message.id) : view.open?.kind === "report" && findReportGroup(view.open.session_id) === findReportGroup(message.session_id);
}

function drawRowSource(message, source) {
  const ship = findShip(message.session_id), repo = findRepo(message), name = message.ship || ship?.name;
  if (ship) {
    const button = makeButton(undefined, () => zoomTo(ship.repo, ship.session_id), { "aria-label": `Show only ${name}`, "data-field": `ship ${message.id}` }, source);
    drawShip(ship, button);
    button.append(name);
  } else makeElement("span", { text: `${name}, has left` }, source);
  if (!view.planet && fleet.planets.some(planet => planet.name === repo)) {
    makeButton(`at ${repo}`, () => zoomTo(repo), { "aria-label": `Show only ${repo}`, "data-field": `planet ${message.id}` }, source);
  } else if (!view.planet) makeElement("span", { text: describePlace(repo) }, source);
  const mission = !view.mission && findMission(ship?.mission);
  if (mission) makeButton(`on ${mission.name}`, () => zoomTo(null, null, mission.id), { "aria-label": `Show only the mission ${mission.name}`, "data-field": `mission ${message.id}` }, source);
}

function drawRow({ message, earlier }, container) {
  const row = makeElement("div", { class: "row", "data-open": checkRowOpen({ message }) && "" }, container);
  makeElement("span", { class: `icon ${findKind(message)}`, "aria-hidden": "true" }, row);
  const title = makeButton(undefined, () => openMessage(message), { class: "row-title", "data-field": `row ${message.id}` }, row);
  const text = makeElement("span", { class: "row-text" }, title);
  const briefing = message.kind === "report" && !view.session && findBriefing(message.session_id);
  makeElement("b", { text: briefing ? "Briefing" : message.title }, text);
  const preview = briefing ? briefing.preview : message.preview;
  if (preview) text.append(` ${preview}`);
  makeAge(message.created_at, title);
  const source = makeElement("div", { class: "row-source" }, row);
  if (!view.session) drawRowSource(message, source);
  if (message.kind === "pr") drawPullRequestState(message, source);
  if (earlier) makeElement("span", { class: "more", text: `+${earlier} earlier` }, source);
}

function drawRows(container, rows) {
  if (!rows.length) makeElement("p", { class: "empty", text: view.words ? `No message has "${view.words}".` : "Nothing here needs you." }, container);
  let last = null;
  for (const row of rows) {
    const kind = findKind(row.message);
    if (kind !== last) {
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
  const search = findElement("search"), place = findShip(view.session)?.name || findMission(view.mission)?.name || (view.planet === MACHINE_PLACE ? "this machine" : view.planet) || "all planets";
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
  const shown = rows.map(row => [row, checkRowOpen(row), findShip(row.message.session_id), findMission(findShip(row.message.session_id)?.mission), findBriefing(row.message.session_id)?.preview]);
  redrawElement("rows", [view, shown, fleet.planets], container => drawRows(container, rows));
}

// The reader

function drawReaderHeading(heading) {
  const session = view.talking || view.open?.session_id, ship = findShip(session);
  if (!session) return;
  const name = ship?.name || view.open.ship || "A ship that left", repo = view.talking ? ship.repo : findRepo(view.open);
  if (ship) {
    const button = makeButton(undefined, () => zoomTo(ship.repo, session), { class: "ship-name", "aria-label": `Show only ${name}`, "data-field": "reader-ship" }, heading);
    drawShip(ship, button);
    button.append(name);
  } else makeElement("b", { text: name }, heading);
  if (repo) {
    const place = makeElement("span", { text: `${describePlace(repo)}, ${view.talking ? STATES[ship.state].toLowerCase() : ""}` }, heading);
    if (!view.talking) makeAge(view.open.created_at, place, { "data-past": "" });
  }
  if (view.talking) {
    makeButton("Close the conversation", closeConversation, { class: "aside", "data-field": "close-talk" }, heading);
    return;
  }
  const others = countKinds(listShipMessages(session).filter(({ id, kind }) => id !== view.open.id && kind !== "pr" && !(kind === "report" && view.open.kind === "report")));
  if (ship && !view.session && others.length) {
    makeButton(`Also from this ship: ${describeCounts(others)}`, () => zoomTo(ship.repo, session), { class: "aside", "data-field": "others" }, heading);
  }
}

function describeEmptyReader() {
  const ship = findShip(view.session), reports = fleet.messages.filter(message => message.kind === "report" && matchZoom(message)).length;
  const orders = ship?.orders ? `Your last orders: ${ship.orders}` : "", mission = findMission(view.mission);
  if (!fleet.paired) return ["Open the link the bridge printed", "It shows what each ship needs and lets you answer here. The bridge opens it for you while no browser is paired. To pair this browser too, delete bridge-keys in ~/.agentfleet and restart the bridge."];
  if (!fleet.ships.length) return ["No ships yet", "Start a Claude Code session and it shows here."];
  if (mission) {
    const ships = listNames(mission.ships.map(session => findShip(session)?.name).filter(Boolean));
    return [`The mission ${mission.name}`, `Led by ${findShip(mission.lead)?.name || "a ship that left"}, with ${ships}.`];
  }
  if (!listRows().length && fleet.messages.some(matchZoom)) return ["Nothing to open here", "The tab or the search hides the messages waiting on you.", orders];
  if (reports) return [KINDS.report.describe(reports) + (ship ? ` from ${ship.name}` : view.planet ? ` from ${view.planet}` : ""), "Pick one in the list to read it.", orders];
  if (ship) return [`${ship.name} needs nothing from you`, orders];
  return [view.planet ? `Nothing waits on you ${describePlace(view.planet)}` : "Nothing waits on you", "The next message shows up in the list."];
}

function drawEmptyReader(card) {
  const [title, ...lines] = describeEmptyReader();
  const message = makeElement("div", { class: "message" }, card);
  makeElement("h2", { text: title }, message);
  for (const text of lines.filter(Boolean)) makeElement("p", { class: "hint", text }, message);
  const mission = findMission(view.mission);
  if (!fleet.paired || !(mission || findShip(view.session))) return;
  const briefing = mission ? findMissionBriefing(mission.id) : findBriefing(view.session);
  if (briefing) {
    drawBriefing(briefing, message);
    const list = makeElement("div", { class: "reports" }, message);
    for (const report of listBriefingReports(briefing)) drawReport(report, list);
  }
  const actions = makeElement("div", { class: "actions" }, message);
  if (mission) makeButton("End mission", () => endMission(mission), { "data-field": "end-mission" }, actions);
  else makeButton("Open the conversation", () => openConversation(view.session), { "data-field": "talk" }, actions);
}

function drawReader() {
  const { open, talking } = view, session = talking || (open?.kind === "step" ? findStepShip(open) : open?.session_id);
  const color = talking || !open ? "line" : findKind(open);
  document.querySelector("main").toggleAttribute("data-talking", Boolean(talking));
  findElement("reader").style.setProperty("--kind", `var(--${color})`);
  findElement("card").hidden = Boolean(talking);
  findElement("scroll").hidden = !talking;
  const waiting = open && checkWaiting(open), messages = listShipMessages(session), ship = findShip(session);
  if (shownMessage !== open?.id) findElement("reader").scrollTop = 0;
  shownMessage = open?.id;
  redrawElement("reader-heading", [talking, view.session, open, ship, messages.map(({ id }) => id)], drawReaderHeading);
  drawOrders(ship || (open ? null : findShip(view.session || findMission(view.mission)?.lead)));
  if (talking) {
    // Both show the same unsent answers, so the card is drawn again when the conversation closes.
    delete drawn.card;
    drawWaitingHails();
    return;
  }
  pauseClicks("card", [open?.id, open?.kind !== "pr" && open?.options, open?.request?.key, sentAnswers.get(open?.id), findElement("ship-links").offsetHeight]);
  const reports = open?.kind === "report" && [messages.filter(({ kind }) => kind === "report"), [...shownReports]];
  const briefing = open?.kind === "report" ? findBriefing(open.session_id) : view.mission ? findMissionBriefing(view.mission) : findBriefing(view.session);
  const content = open ? [open, waiting, view.session, Boolean(ship), ship?.listening, open.kind === "pr" && ship?.state, reports, briefing, notices[open.id], sentAnswers.get(open.id)]
    : view.day ? [view.day, countKinds(fleet.messages)] : [describeEmptyReader(), view.session, view.mission, briefing, briefing && [...shownReports]];
  redrawElement("card", content, card => open ? drawMessage(open, card) : view.day ? drawDay(view.day, card) : drawEmptyReader(card));
}

// Refresh

function drawBridge() {
  const hails = countKinds(fleet.messages).find(([kind]) => kind === "hail")?.[1];
  const counts = describeCounts(countKinds(fleet.messages));
  const size = `${fleet.ships.length} ${fleet.ships.length === 1 ? "ship" : "ships"} at ${fleet.planets.length} ${fleet.planets.length === 1 ? "planet" : "planets"}.`;
  document.title = hails ? `(${hails}) Bridge` : "Bridge";
  findElement("summary").textContent = fleet.paired ? `${size} ${counts ? `Waiting on you: ${counts}.` : "Nothing waits on you."}` : size;
  findElement("today").hidden = !fleet.paired;
  findElement("today").setAttribute("aria-pressed", String(Boolean(view.day)));
  drawViewscreen();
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
  if (view.mission && !findMission(view.mission)) view.mission = null;
  const shown = view.planet === MACHINE_PLACE ? fleet.messages.some(message => findRepo(message) === MACHINE_PLACE) : fleet.planets.some(({ name }) => name === view.planet);
  if (view.planet && !shown) view.planet = null;
  if (!fleet.paired) view.open = null;
  view.open = fleet.messages.find(({ id }) => id === view.open?.id) || view.open;
  for (const message of fleet.messages) if (openedReports.has(message.id)) openedReports.set(message.id, message);
  if (view.open && sentAnswers.has(view.open.id) && !checkWaiting(view.open)) openNextMessage(rows);
  // A hail that opened by itself would hide the order box in the middle of a word.
  if (!document.activeElement?.closest("#order-box")?.querySelector("textarea")?.value) openFirstMessage();
}

async function refreshBridge() {
  const count = ++refreshCount;
  const nextFleet = await (await callBridge("/api/fleet")).json();
  if (count !== refreshCount) return;
  const rows = listRows();
  returnLostOrders(nextFleet);
  fleet = nextFleet;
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
findElement("today").addEventListener("click", openDay);
window.addEventListener("hashchange", pairBrowser);
pairBrowser().finally(refreshForever);
