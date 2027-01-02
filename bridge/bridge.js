const REFRESH_MS = 2000;
const KINDS = {
  hail: { describe: count => `${count} ${count === 1 ? "hail" : "hails"}` },
  dock: { describe: count => `${count} to dock` },
  step: { describe: count => `${count} ${count === 1 ? "step" : "steps"}` },
  report: { describe: count => `${count} ${count === 1 ? "report" : "reports"}` },
};
const STATES = { hailing: "Hailing you", docking: "Asking to dock", reporting: "Report in", underway: "Under way", standing_by: "Standing by" };
const STEPS_KEY = "steps";
const ENDED_KEY = "ended";
const view = { mission: null, open: null, picked: false, overview: false, talking: null, words: "", allPagesOf: null, day: null, ended: null, settings: null };
const openedReports = new Map();
// The reports you opened while they were cards; the bridge can open the others you read again as update cards.
const openedCards = new Set();
const shownReports = new Set();
let fleet = { paired: false, ships: [], messages: [], step_pull_requests: [], unlisted_pull_requests: [], orders: [], briefings: [], missions: [], ended_missions: [], repos: [], checklists: [] };
let lastClear = null;
let shownCard;
let refreshCount = 0;

// What the page holds

const findKind = message => ({ pr: "dock", report: "report", step: "step" })[message.kind] || "hail";
const findShip = session => fleet.ships.find(ship => ship.session_id === session);
const findRepo = message => message.repo || (findShip(message.session_id) || findEndedShip(message.session_id))?.repo;
const findMission = id => fleet.missions.find(mission => mission.id === id);
// A ship that ended stays under its mission, with the pull requests it left open, and so do the ships of a mission that ended today.
const findEndedMission = session => [...fleet.missions, ...fleet.ended_missions].find(mission => mission.ended?.some(ship => ship.session_id === session));
const findEndedShip = session => findEndedMission(session)?.ended.find(ship => ship.session_id === session);
// A ship on no mission is a mission of one; its reports, like a mission's, count as read once you leave it.
const findShipKey = session => {
  const ship = findShip(session), mission = ship?.mission ?? findEndedMission(session)?.id;
  if (!mission || (ship && !ship.mission && listMissions().some(({ key }) => key === `s${session}`))) return `s${session}`;
  return fleet.missions.some(({ id }) => id === mission) ? `m${mission}` : ENDED_KEY;
};
// A step belongs to every ship waiting on it, and has the machine as its place when it isn't about a repo.
const checkShipMessage = (message, session) => message.kind === "step" ? message.waiters.some(waiter => waiter.session_id === session) : message.session_id === session;
const listShipMessages = session => fleet.messages.filter(message => checkShipMessage(message, session));
// A reply to your order, an update to a pull request or a call auto mode refused comes first, then what blocks a ship, then pull requests, then steps, which often wait on one.
const checkReply = message => message.kind === "report" && Boolean(message.options?.order);
// The bridge decides which reports that pushed open as an update: once the pull request's Review line fills in again, or at once for a reply.
const checkUpdate = message => message.kind === "report" && Boolean(message.update);
const checkCardReport = message => checkReply(message) || checkUpdate(message);
// A call auto mode refused opens on top like a reply, but waits on you as a hail: leaving its mission doesn't read it.
const checkTopCard = message => checkCardReport(message) || message.kind === "refusal";
const checkPinned = (entry, { mission, session_id }) => (mission ? entry.mission?.id === mission : entry.ships.includes(session_id));
// Ships on one mission can pin the same release checklist, and it shows once.
const listChecklists = entry => fleet.checklists.filter((checklist, at, all) => checkPinned(entry, checklist) && all.findIndex(other => other.url === checklist.url && checkPinned(entry, other)) === at);
// Replies and hails come first; the briefing orders pull requests and steps, and those it doesn't name follow by kind.
const rankItem = (message, order) => {
  if (checkTopCard(message)) return -2;
  if (findKind(message) === "hail") return -1;
  const at = order.indexOf(message.id);
  return at >= 0 ? at : order.length + Object.keys(KINDS).indexOf(findKind(message));
};
const listWaits = entry => {
  const order = findEntryBriefing(entry)?.order || [];
  return (entry?.messages || []).filter(message => message.kind !== "report" || checkCardReport(message)).sort((a, b) => rankItem(a, order) - rankItem(b, order));
};
const MACHINE_PLACE = "/";
const describePlace = repo => repo === MACHINE_PLACE ? "on this machine" : `at ${repo}`;
const listNames = names => new Intl.ListFormat("en", { type: "conjunction" }).format(names);
// A pull request an open step lists waits on you there, with no row of its own.
const findWaiting = id => [...fleet.messages, ...fleet.step_pull_requests].find(message => message.id === id);
const checkWaiting = message => Boolean(findWaiting(message.id));

function countKinds(messages) {
  return Object.keys(KINDS).map(kind => [kind, messages.filter(message => findKind(message) === kind).length]).filter(([, count]) => count);
}

const describeCounts = counts => counts.map(([kind, count]) => KINDS[kind].describe(count)).join(", ");

/** The list: the steps no running ship waits on, the missions starting, then the missions with what waits longest first. */
function listMissions() {
  // A session still open in its terminal after its mission ended shows under Ended, and on its own only while something of it waits on you.
  const underEnded = new Set(fleet.ended_missions.flatMap(mission => mission.ended.filter(ship => ship.terminal === "open").map(ship => ship.session_id)));
  const missions = [
    ...fleet.missions.map(mission => ({ key: `m${mission.id}`, name: mission.name, lead: mission.lead, ships: mission.ships, mission })),
    ...fleet.ships.filter(ship => !ship.mission).map(ship => ({ key: `s${ship.session_id}`, name: ship.name, lead: ship.session_id, ships: [ship.session_id] })),
  ].map(entry => {
    const sessions = [...entry.ships, ...(entry.mission?.ended || []).map(ship => ship.session_id)];
    return { ...entry, messages: fleet.messages.filter(message => sessions.some(session => checkShipMessage(message, session))) };
  }).filter(entry => entry.mission || !underEnded.has(entry.lead) || listWaits(entry).length);
  // The page's messages come hails first, then steps, pull requests and reports, so a mission's first one places it.
  const place = entry => entry.mission?.starting ? -1 : entry.messages.length ? fleet.messages.indexOf(entry.messages[0]) : fleet.messages.length;
  missions.sort((a, b) => place(a) - place(b));
  const steps = fleet.messages.filter(message => message.kind === "step" && !message.waiters.some(waiter => findShip(waiter.session_id)));
  const listed = steps.length ? [{ key: STEPS_KEY, name: "Your steps", lead: null, ships: [], messages: steps }, ...missions] : missions;
  return fleet.ended_missions.length ? [...listed, listEndedToday()] : listed;
}

function listEndedToday() {
  const sessions = fleet.ended_missions.flatMap(mission => mission.ended.map(ship => ship.session_id));
  return { key: ENDED_KEY, name: "Ended", lead: null, ships: [], ended: fleet.ended_missions, messages: fleet.messages.filter(message => sessions.includes(message.session_id)) };
}

const describeMissionCount = count => `${count} ${count === 1 ? "mission" : "missions"}`;

// Unless the reader is on a mission, it shows the one whose card is open, else the first that waits on you: one starting sorts above it.
const findShownMission = (missions = listMissions()) => missions.find(({ key }) => key === view.mission)
  || missions.find(entry => entry.messages.some(checkRowOpen)) || missions.find(entry => listWaits(entry).length) || missions[0];
const findCardTop = () => findElement("card").querySelector(".current")?.getBoundingClientRect().top;
const checkTyping = () => Boolean(document.activeElement?.closest("#order-box")?.querySelector("textarea")?.value);
// A mission's briefing is its own, whichever mission its lead is on now; a mission of one has its ship's.
const findEntryBriefing = entry => entry?.mission ? findMissionBriefing(entry.mission.id) : entry?.lead && findBriefing(entry.lead);

// A reply on a step goes to a ship of the mission you opened it from, else to its writer, else to any waiting ship that takes orders.
const findStepShip = step => {
  const listening = step.waiters.filter(waiter => waiter.listening), shown = findShownMission()?.ships || [];
  const ship = step.waiters.find(waiter => shown.includes(waiter.session_id)) || listening.find(waiter => waiter.session_id === step.session_id) || listening[0];
  return ship?.session_id || step.session_id;
};

function describeMessageText(message) {
  const ship = findShip(message.session_id);
  const details = message.kind === "step" ? [`step ${message.id}`, ...Object.values(message.options), ...message.waiters.map(waiter => waiter.ship), ...listStepPullRequests(message).map(describeMessageText)] : [];
  return [message.title, message.text, ...details, message.url, message.ship || ship?.name, findRepo(message)].join(" ");
}

function matchMission(entry) {
  const ships = entry.ships.map(findShip).filter(Boolean);
  const ended = (entry.ended || []).flatMap(mission => [mission.name, ...mission.ended.map(ship => ship.name)]);
  const text = [entry.name, ...ships.flatMap(ship => [ship.name, ship.repo]), ...(entry.mission?.repos || []), ...ended, ...entry.messages.map(describeMessageText)].join(" ").toLowerCase();
  return view.words.toLowerCase().split(/\s+/).every(word => text.includes(word));
}

function describeMissionLine(entry) {
  const ships = entry.ships.map(findShip).filter(Boolean), repos = [...new Set(ships.map(ship => ship.repo))];
  if (entry.key === STEPS_KEY) return "No running session waits on these steps.";
  if (entry.key === ENDED_KEY) return `${describeMissionCount(entry.ended.length)} ended or went quiet. Open one to resume its ships.`;
  if (entry.mission?.starting) return entry.mission.error ? "Its lead didn't start." : `Starting at ${listNames(entry.mission.repos)}.`;
  if (!entry.mission) return `One ${ships[0].runtime === "codex" ? "Codex " : ""}session at ${ships[0].repo}. ${STATES[ships[0].state]}.`;
  const lead = findShip(entry.lead)?.name;
  return `${lead ? `Led by ${lead}, ` : ""}${ships.length} ${ships.length === 1 ? "ship" : "ships"} at ${listNames(repos)}.`;
}

// What you do

function showReport(report, shown) {
  if (!shown) {
    shownReports.delete(report.id);
    return;
  }
  shownReports.add(report.id);
  markReportOpened(report);
}

function markReportOpened(report) {
  openedReports.set(report.id, report);
  if (checkCardReport(report)) openedCards.add(report.id);
}

function forgetReports(ids) {
  for (const id of ids) {
    openedReports.delete(id);
    openedCards.delete(id);
    shownReports.delete(id);
  }
}

/** Marks the reports of the missions you opened as read once you go to another mission. */
function leaveMission(nextKey) {
  const left = [...openedReports.values()].filter(report => findShipKey(report.session_id) !== nextKey);
  const read = left.filter(checkWaiting).map(report => report.id);
  const plain = read.filter(id => !openedCards.has(id));
  forgetReports(left.map(report => report.id));
  if (!read.length) return;
  fleet.messages = fleet.messages.filter(({ id }) => !read.includes(id));
  callBridge("/api/entries/resolve", { ids: read, plain }).finally(refreshBridge);
}

/** Opens a mission on what waits longest. Its reports count as read once you leave, if nothing waited above them. */
function pickMission(key) {
  view.settings = null;
  leaveMission(key);
  if (key === ENDED_KEY) return void openEndedMission(fleet.ended_missions[0]);
  Object.assign(view, { mission: key, open: null, picked: false, overview: false, talking: null, day: null, ended: null });
  const entry = listMissions().find(each => each.key === key), briefing = findEntryBriefing(entry);
  if (!listWaits(entry).length) markReportsOpened(entry);
  if (briefing) refreshBriefing(briefing);
  drawBridge();
  if (matchMedia("(max-width: 900px)").matches) findElement("reader").scrollIntoView();
}

/** Shows the mission's briefing, ships and reports in the reader; its reports count as read once you leave. */
function openOverview(entry) {
  lastClear = null;
  Object.assign(view, { mission: entry.key, open: null, picked: true, overview: true, talking: null, day: null });
  markReportsOpened(entry);
  const briefing = findEntryBriefing(entry);
  if (briefing) refreshBriefing(briefing);
  drawBridge();
}

function openEndedMission(mission) {
  lastClear = null;
  Object.assign(view, { mission: ENDED_KEY, open: null, picked: true, overview: true, talking: null, day: null, ended: mission.id });
  markReportsOpened({ messages: listEndedReports(mission) });
  drawBridge();
}

function openShip(key, session) {
  if (view.mission !== key || view.open || view.day || view.settings) pickMission(key);
  if (fleet.paired) openConversation(session);
}

function openMessage(message) {
  lastClear = null;
  Object.assign(view, { mission: findShownMission()?.key || null, open: message, picked: true, overview: false, talking: null, day: null });
  if (checkCardReport(message)) markReportOpened(message);
  drawBridge();
  if (matchMedia("(max-width: 900px)").matches) findElement("reader").scrollIntoView();
}

/** The card a mission's page opens on: the one you picked, else the first item. None opens while you type an order, since a picker would hide the box. */
function chooseCard() {
  const first = listWaits(findShownMission())[0];
  // A reply to your order, or a call auto mode refused, takes the place of a card the page opened for you, since it is what you wait for.
  const onTop = checkTopCard(first || {}) && view.open?.id !== first.id && !view.picked;
  if (view.day || (view.open && !onTop) || view.overview || checkTyping()) return;
  Object.assign(view, { open: first || null, picked: false });
  if (onTop && checkCardReport(first)) markReportOpened(first);
}

function markReportsOpened(entry) {
  for (const report of (entry?.messages || []).filter(message => message.kind === "report")) markReportOpened(report);
}

/** After a card, the reader stays on its mission while anything there waits on you, then goes on to the next mission that does, or stays on the reports, read if you answered here. */
function openNextWait(key, answered) {
  Object.assign(view, { open: null, overview: false });
  const missions = listMissions(), shown = missions.find(entry => entry.key === key), next = missions.find(entry => listWaits(entry).length);
  if (!shown) return;
  if (!listWaits(shown).length && next) return void (leaveMission(next.key), view.mission = null);
  view.mission = key;
  if (!next && answered && !view.talking) markReportsOpened(shown);
}

async function openDay() {
  view.settings = null;
  if (view.day?.loading) return void drawBridge();
  leaveMission(null);
  const day = { loading: true };
  Object.assign(view, { open: null, overview: false, talking: null, day });
  drawBridge();
  const response = await callBridge("/api/today", {}).catch(() => null);
  if (view.day !== day) return;
  view.day = response?.ok ? await response.json() : { error: "The bridge didn't answer", merged: [], closed: [], steps_done: [], steps_open: [] };
  drawBridge();
}

async function endMission(mission) {
  const response = await callBridge(`/api/missions/${mission.id}/end`, {}).catch(() => null);
  if (response && !response.ok && response.status !== 409) findElement("trouble").textContent = "The bridge refused that. Reload the page and try again.";
  leaveMission(null);
  view.mission = null;
  await refreshBridge();
}

async function retryMission(mission) {
  const response = await callBridge(`/api/missions/${mission.id}/retry`, {}).catch(() => null);
  if (response && !response.ok && response.status !== 409) findElement("trouble").textContent = "The bridge refused that. Reload the page and try again.";
  await refreshBridge();
}

async function changeMessages(action, ids) {
  const response = await callBridge(`/api/entries/${action}`, { ids }).catch(() => null);
  if (response && !response.ok) findElement("trouble").textContent = "The bridge refused that. Reload the page and try again.";
  return Boolean(response?.ok);
}

async function clearMessages(messages, text) {
  const ids = messages.map(({ id }) => id), { open } = view;
  if (await changeMessages("resolve", ids)) dropMessages(ids, text, open);
}

async function finishStep(step) {
  const { open } = view;
  const response = await callBridge(`/api/steps/${step.id}/done`, { edits: step.edits.length }).catch(() => null);
  if (!response?.ok) {
    await refreshBridge();
    return;
  }
  const { checked_by: ships } = await response.json();
  const busy = step.waiters.filter(waiter => ships.includes(waiter.ship)).every(waiter => findShip(waiter.session_id)?.in_turn);
  const when = busy ? (ships.length === 1 ? " at its next tool call" : " at their next tool calls") : "";
  dropMessages([step.id], `Done. ${ships.length ? `${listNames(ships)} ${ships.length === 1 ? "checks" : "check"} it${when}.` : "Nobody checks it."}`, open);
}

/** Takes messages off the page at once, with a way to undo it, and opens the next one. */
function dropMessages(ids, text, open) {
  lastClear = { ids, text, open, mission: findShownMission()?.key };
  removeMessages(ids, lastClear.mission);
}

function removeMessages(ids, mission = findShownMission()?.key) {
  forgetReports(ids);
  for (const list of ["messages", "step_pull_requests"]) fleet[list] = fleet[list].filter(({ id }) => !ids.includes(id));
  if (view.open && ids.includes(view.open.id)) openNextWait(mission, true);
  drawBridge();
  refreshBridge();
}

/** Start or decline a worker a lead asked for; neither can be undone, since a started worker runs and the lead hears of either. */
async function answerWorkerRequest(request, action) {
  const response = await callBridge(`/api/workers/${request.id}/${action}`, {}).catch(() => null);
  if (response?.ok) removeMessages([request.id]);
  else refreshBridge();
}

/** Puts messages back and opens `open` again, unless you went to another message or mission meanwhile. */
async function restoreMessages({ ids, open, mission }) {
  const before = view.open?.id;
  forgetReports(ids);
  if (!await changeMessages("restore", ids)) return;
  lastClear = null;
  if (view.open?.id === before && [mission, null].includes(view.mission) && open) Object.assign(view, { open, picked: true });
  await refreshBridge();
}

// The open mission's items

function describeOverviewLine(entry) {
  const reports = entry.messages.filter(({ kind }) => kind === "report").length;
  return findEntryBriefing(entry)?.preview || (reports ? `${KINDS.report.describe(reports)} since you looked.` : findShip(entry.lead)?.orders || "Its ships and their reports.");
}

function drawOverviewRow(entry, container) {
  const row = makeElement("div", { class: "row overview", "data-open": !view.open && !view.day && "" }, container);
  makeElement("span", { class: "icon report", "aria-hidden": "true" }, row);
  const title = makeButton(undefined, () => openOverview(entry), { class: "overview-title", "data-field": "overview" }, row);
  const text = makeElement("span", { class: "row-text" }, title);
  makeElement("b", { text: "Briefing" }, text);
  text.append(` ${describeOverviewLine(entry)}`);
}

function drawItems(entry, items, container) {
  if (!fleet.paired) return;
  if (!entry) return void makeElement("p", { class: "empty", text: "No ships yet." }, container);
  const head = makeElement("div", { class: "mission-head", "data-failed": Boolean(entry.mission?.error) && "" }, container);
  makeElement("h2", { text: entry.name }, head);
  makeElement("p", { class: "mission-line", text: describeMissionLine(entry) }, head);
  if (entry.key === ENDED_KEY) return void drawEndedMissionRows(entry, items, container);
  if (entry.key !== STEPS_KEY) drawOverviewRow(entry, container);
  for (const message of items) drawRow(message, container);
  if (!items.length) makeElement("p", { class: "empty", text: "Nothing waits on you here." }, container);
}

function drawChecklistRow(checklist, container) {
  const row = makeElement("div", { class: "row checklist" }, container);
  makeElement("span", { class: "icon page", "aria-hidden": "true" }, row);
  const text = makeElement("span", { class: "row-text" }, row);
  makeElement("b", { text: "Release checklist" }, text);
  text.append(` ${checklist.url.replace(/^https?:\/\//, "")}`);
  const source = makeElement("div", { class: "row-source" }, row);
  makeElement("a", { class: "row-link", href: checklist.url, target: "_blank", rel: "noopener", text: "Open ↗", "aria-label": "Open the release checklist" }, source);
  makeButton("Dismiss", () => dismissChecklist(checklist), { class: "row-link", "data-field": `dismiss checklist ${checklist.id}` }, source);
}

async function dismissChecklist(checklist) {
  const ids = fleet.checklists.filter(({ url }) => url === checklist.url).map(({ id }) => id);
  if (!(await changeMessages("resolve", ids))) return;
  fleet.checklists = fleet.checklists.filter(({ id }) => !ids.includes(id));
  drawBridge();
}

function drawEndedMissionRows(entry, items, container) {
  for (const mission of entry.ended) {
    const row = makeElement("div", { class: "row overview", "data-open": view.ended === mission.id && !view.open && "" }, container);
    makeElement("span", { class: "icon report", "aria-hidden": "true" }, row);
    const title = makeButton(undefined, () => openEndedMission(mission), { class: "overview-title", "data-field": `ended-mission ${mission.id}` }, row);
    const text = makeElement("span", { class: "row-text" }, title);
    makeElement("b", { text: mission.name }, text);
    text.append(` ${describeEndedMission(mission)}`);
    const sessions = mission.ended.map(ship => ship.session_id);
    for (const message of items.filter(item => sessions.includes(item.session_id))) drawRow(message, container);
  }
}

function describeQuietTime(seconds) {
  const time = new Date(seconds * 1000), day = time.toDateString() === new Date().toDateString() ? {} : { month: "short", day: "numeric" };
  return time.toLocaleString([], { ...day, hour: "numeric", minute: "2-digit" });
}

const describeEndedMission = mission => `${mission.ended.length} ${mission.ended.length === 1 ? "ship" : "ships"}, ${mission.open || mission.lone ? "quiet since" : "ended at"} ${describeQuietTime(mission.ended_at)}.`;

function drawInbox() {
  findElement("search").hidden = !fleet.paired;
  drawReturnedOrders();
  findElement("undo-bar").hidden = !lastClear;
  redrawElement("undo-bar", lastClear, bar => {
    if (!lastClear) return;
    const clear = lastClear;
    makeElement("span", { text: clear.text }, bar);
    makeButton("Undo", () => restoreMessages(clear), { "data-field": "undo" }, bar);
  });
  const entry = findShownMission(), items = listWaits(entry);
  const shown = [
    fleet.paired, entry?.key, entry?.name, entry && [describeMissionLine(entry), describeOverviewLine(entry)], items, view.open?.id, Boolean(view.day),
    entry?.ended, view.ended,
  ];
  redrawElement("rows", shown, container => drawItems(entry, items, container));
  // Below the list, so a long list never scrolls it out of view.
  const checklists = fleet.paired && entry ? listChecklists(entry) : [];
  redrawElement("checklists", checklists, container => checklists.forEach(checklist => drawChecklistRow(checklist, container)));
}

// The reader

function drawReaderHeading(heading) {
  const ship = findShip(view.talking);
  if (!ship) return;
  const label = makeElement("span", { class: "ship-name" }, heading);
  drawShip(ship, label);
  label.append(nameShip(ship.name, ship.session_id));
  makeElement("span", { text: `${describePlace(ship.repo)}, ${STATES[ship.state].toLowerCase()}` }, heading);
  // Only a background session can be stopped from here or opened in a terminal; one in a terminal is closed there.
  if (ship.session_kind === "background") {
    const command = `claude attach ${ship.session_id.slice(0, 8)}`, attach = makeElement("span", { class: "attach", "data-field": "attach" }, heading);
    makeElement("code", { text: command, title: "Opens this session in a terminal" }, attach);
    makeButton("Copy", () => navigator.clipboard.writeText(command), { "aria-label": "Copy the command" }, attach);
    makeButton("Stop", () => stopShip(ship), { "aria-label": `Stop ${ship.name}`, "data-field": "stop-ship" }, heading);
  }
  makeButton("Close the conversation", closeConversation, { class: ship.session_kind === "background" ? "" : "aside", "data-field": "close-talk" }, heading);
}

async function stopShip(ship) {
  await callBridge(`/api/ships/${ship.session_id}/stop`, {}).catch(() => null);
  refreshBridge();
}

async function dismissShip(ship, note) {
  const response = await callBridge(`/api/ships/${ship.session_id}/dismiss`, {}).catch(() => null);
  if (!response?.ok) note.textContent = response ? await response.text() : "The bridge didn't answer. Try again.";
  refreshBridge();
}

async function resumeShip(ship, note, button) {
  button.disabled = true;
  note.textContent = "Resuming…";
  const response = await callBridge(`/api/ships/${ship.session_id}/resume`, {}).catch(() => null);
  note.textContent = response?.ok ? "Resumed. It joins the strip within seconds." : response ? await response.text() : "The bridge didn't answer. Try again.";
  button.disabled = Boolean(response?.ok);
  refreshBridge();
}

/** A step's row stays highlighted while a pull request it lists, with no row of its own, is open. */
function checkRowOpen({ id, kind, pull_requests: listed }) {
  const open = view.open?.id;
  return open === id || kind === "step" && fleet.step_pull_requests.some(pullRequest => pullRequest.id === open) && listed.some(pullRequest => pullRequest.id === open);
}

function drawRow(message, container) {
  const row = makeElement("div", { class: "row", "data-open": checkRowOpen(message) && "", "data-reply": checkCardReport(message) && "" }, container);
  makeElement("span", { class: `icon ${findKind(message)}`, "aria-hidden": "true" }, row);
  const title = makeButton(undefined, () => openMessage(message), { class: "row-title", "data-field": `row ${message.id}` }, row);
  const text = makeElement("span", { class: "row-text" }, title);
  makeElement("b", { text: message.title }, text);
  if (message.preview) text.append(` ${message.preview}`);
  makeAge(message.created_at, title);
  const source = makeElement("div", { class: "row-source" }, row);
  makeElement("span", { text: `${message.kind === "step" ? `Step ${message.id} · ` : checkReply(message) ? "Reply · " : checkUpdate(message) ? "Update · " : ""}${describeSource(message)}` }, source);
  if (message.kind !== "pr") return;
  drawPullRequestState(message, source);
  drawFixState(message, source);
  drawGitHubLink(message, source, { class: "row-link", text: "GitHub ↗", "aria-label": `${message.title} on GitHub` });
}

// The agent of a worker or a Codex session shows beside its name, since its hails and pull requests come to you beside other ships'.
const nameShip = (name, session) => {
  const ship = findShip(session) || findEndedShip(session);
  return ship?.runtime === "codex" ? `${name} (Codex)` : ship?.worker ? `${name} (Claude)` : name;
};

function describeSource(message) {
  const ships = message.kind === "step"
    ? message.waiters.map(waiter => nameShip(waiter.ship, waiter.session_id))
    : [nameShip(message.ship || (findShip(message.session_id) || findEndedShip(message.session_id))?.name || "a ship that left", message.session_id)];
  // A worker request's repo is where the worker would run, not where the lead is.
  const place = message.kind === "worker" ? findShip(message.session_id)?.repo : findRepo(message);
  return `${listNames(ships)} ${describePlace(place)}`;
}

/** The card a mission's page is open on, with where it comes from, answered in place. */
function drawCard(message, parent) {
  const box = makeElement("section", { class: "current", style: { "--kind": `var(--${findKind(message)})` }, "data-field": `current ${message.id}` }, parent);
  const source = makeElement("p", { class: "current-source", text: `${describeSource(message)}, ` }, box);
  makeAge(message.created_at, source, { "data-past": "" });
  drawMessage(message, box);
}

function describeEmptyReader() {
  if (!fleet.paired) return ["This browser isn't paired", "Pairing lets it see what each ship needs and answer here. Each time the bridge starts, it opens its pairing link in your default browser, and a bridge tab already open there is paired again too."];
  return ["No ships yet", "Press New mission, or start Claude Code or Codex in a terminal, and it shows here."];
}

function drawMissionChips(entry, parent) {
  const chips = makeElement("div", { class: "ship-chips" }, parent);
  for (const ship of entry.ships.map(findShip).filter(Boolean)) {
    const role = ship.runtime === "codex" ? "Codex session" : ship.worker ? "Claude worker" : entry.mission && ship.session_id === entry.lead ? "Lead" : entry.mission ? "Ship" : "Session";
    const chip = makeButton(undefined, () => openConversation(ship.session_id), {
      class: "ship-chip", ...describeShipLook(ship), title: `Open the conversation with ${ship.name}`, "data-field": `chip ${ship.session_id}`,
    }, chips);
    drawShip(ship, chip);
    const text = makeElement("span", {}, chip);
    makeElement("b", { text: ship.name }, text);
    makeElement("small", { text: `${role} at ${ship.repo}, ${STATES[ship.state].toLowerCase()}` }, text);
    if (ship.working_on) makeElement("small", { class: "working-on", text: ship.working_on, title: ship.working_on }, text);
    if (ship.background.length) makeElement("small", { class: "waiting-on", text: `Waiting on ${listNames(ship.background)}` }, text);
  }
  return chips;
}

function drawEndedShips(entry, parent) {
  makeElement("h3", { text: "Ended" }, parent);
  const chips = makeElement("div", { class: "ship-chips" }, parent);
  for (const ship of entry.mission.ended) {
    const chip = makeElement("div", { class: "ship-chip ended", "data-field": `ended ${ship.session_id}` }, chips);
    const text = makeElement("span", {}, chip);
    makeElement("b", { text: ship.name }, text);
    makeElement("small", { text: `${ship.worker ? "Claude worker" : ship.session_id === entry.lead ? "Lead" : "Ship"} at ${ship.repo}` }, text);
    if (ship.changes_left) makeElement("small", { class: "changes-left", text: `Left ${ship.changes_left} changed ${ship.changes_left === 1 ? "file" : "files"}` }, text);
    if (ship.terminal) makeElement("small", { text: ship.terminal === "open" ? "Open in its terminal" : "Closed" }, text);
    if (ship.terminal === "open") continue;
    const note = makeElement("small", { role: "status" }, text);
    const button = makeButton("Resume", () => resumeShip(ship, note, button), { "aria-label": `Resume ${ship.name}` }, chip);
    if (entry.mission.lone) makeButton("Dismiss", () => dismissShip(ship, note), { "aria-label": `Dismiss ${ship.name}` }, chip);
  }
}

function drawMissionReports(entry, parent) {
  const briefing = findEntryBriefing(entry), unread = entry.messages.filter(({ kind }) => kind === "report");
  // A briefing covers the reports since each ship joined, without API errors; the rest still show, since leaving reads them.
  const reports = briefing ? [...listNewReports(briefing), ...unread.filter(({ id }) => !briefing.reports.some(report => report.id === id))] : unread;
  if (briefing) drawBriefing(briefing, parent);
  if (reports.length) makeElement("h3", { text: `${KINDS.report.describe(reports.length)} ${briefing ? "not in the briefing" : "since you looked"}` }, parent);
  const list = makeElement("div", { class: "reports" }, parent);
  for (const report of reports) drawReport(report, list);
}

function drawMissionPage(card, entry) {
  const page = makeElement("div", { class: "message" }, card);
  if (!fleet.paired || !entry) {
    const [title, ...lines] = describeEmptyReader();
    makeElement("h2", { text: title }, page);
    for (const text of lines) makeElement("p", { class: "hint", text }, page);
    return;
  }
  if (view.open) return void drawCard(view.open, page);
  if (entry.key === ENDED_KEY) return void drawEndedMissionPage(entry, page);
  const kind = entry.key === STEPS_KEY ? "Steps" : entry.mission?.starting ? "Mission, starting" : entry.mission ? "Mission" : "Mission of one";
  makeElement("p", { class: "kicker", text: kind }, page);
  makeElement("h2", { text: entry.name }, page);
  makeElement("p", { class: "hint", text: describeMissionLine(entry) }, page);
  if (entry.mission?.error) drawStartError(entry.mission.error, makeElement("p", { class: "form-error", role: "alert" }, page));
  else if (entry.mission?.cloning?.length) makeElement("p", { class: "hint", text: `${describeClones(entry.mission.cloning)}. The bridge starts the lead once that is done.` }, page);
  else if (entry.mission?.starting) makeElement("p", { class: "hint", text: "The bridge is starting its lead in the background. It joins the strip within seconds." }, page);
  const counts = describeCounts(countKinds(listWaits(entry)));
  makeElement("h3", { text: counts ? `Waits on you: ${counts}, listed on the left` : "Nothing waits on you" }, page);
  const chips = entry.ships.length && drawMissionChips(entry, page);
  // Only an open mission with its lead lists ships you started. A session on none starts its own with its first ship, unless it is a lead's worker.
  if (chips && entry.mission?.starting_ships) drawShipStarts(entry.mission, chips);
  else if (chips && !entry.mission && !findShip(entry.lead).worker && findShip(entry.lead).runtime === "claude") drawShipStarts({ ...entry, starting_ships: [] }, chips);
  if (entry.mission?.ended?.length) drawEndedShips(entry, page);
  drawMissionReports(entry, page);
  const actions = makeElement("div", { class: "actions" }, page);
  if (entry.mission?.error && entry.mission.prompt_saved) makeButton("Try again", () => retryMission(entry.mission), { "data-field": "retry-mission" }, actions);
  if (entry.mission) makeButton(entry.mission.error ? "Dismiss" : "End mission", () => endMission(entry.mission), { "data-field": "end-mission" }, actions);
  else if (entry.lead && !view.open) makeButton("Open the conversation", () => openConversation(entry.lead), { "data-field": "talk" }, actions);
}

const listEndedReports = mission => fleet.messages.filter(message => message.kind === "report" && mission.ended.some(ship => ship.session_id === message.session_id));

function drawEndedMissionPage(entry, page) {
  const mission = entry.ended.find(({ id }) => id === view.ended) || entry.ended[0];
  makeElement("p", { class: "kicker", text: mission.lone ? "Mission of one, ended" : mission.open ? "Mission, every ship stopped" : "Mission, ended" }, page);
  makeElement("h2", { text: mission.name }, page);
  const resume = mission.lone ? "Resume starts it again with its conversation, and Dismiss takes it off this list."
    : mission.open ? "Resume on a ship starts it again with its conversation, and End mission ends the mission."
    : mission.ended.some(ship => ship.terminal !== "open") ? "Resume on a ship starts it again in the background with its conversation, and opens the mission again." : "";
  const terminals = mission.ended.some(ship => ship.terminal === "open")
    ? "Read where each session still open in a terminal says its part stands, then close its terminal with /exit; claude --resume in its folder brings it back." : "";
  makeElement("p", { class: "hint", text: [describeEndedMission(mission), resume, terminals].filter(Boolean).join(" ") }, page);
  if (mission.open) makeButton("End mission", () => endMission(mission), { "data-field": "end-mission" }, makeElement("div", { class: "actions" }, page));
  drawEndedShips({ lead: mission.lead, mission }, page);
  drawMissionReports({ messages: listEndedReports(mission) }, page);
}

function drawReader(top) {
  const { open, talking } = view, entry = findShownMission();
  const session = talking || (open?.kind === "step" ? findStepShip(open) : open?.session_id);
  document.querySelector("main").toggleAttribute("data-talking", Boolean(talking));
  findElement("reader").style.setProperty("--kind", `var(--${talking || !open ? "line" : findKind(open)})`);
  findElement("card").hidden = Boolean(talking);
  findElement("scroll").hidden = !talking;
  const waiting = open && checkWaiting(open), ship = findShip(session);
  // An edit to the open step counts as another card, so the reader shows what changed, at the top, before it takes a click.
  const card = view.day ? "day" : open?.edits?.length ? `${open.id} edited ${open.edits.length}` : open?.id ?? entry?.key;
  if (shownCard !== card) findElement("reader").scrollTop = 0;
  shownCard = card;
  redrawElement("reader-heading", [talking, ship], drawReaderHeading);
  const lead = !open && !talking && !view.day && fleet.paired ? findShip(entry?.lead) : null;
  drawOrders(ship || lead, Boolean(lead && entry.mission));
  if (talking) {
    // Both show the same unsent answers, so the card is drawn again when the conversation closes.
    delete drawn.card;
    drawWaitingHails();
    return;
  }
  const above = !view.day && entry && [describeMissionLine(entry), entry.messages.map(({ id }) => id), entry.mission?.error];
  const listed = open?.kind === "step" && describeListedStates(open);
  const buttons = [
    card, above, listed, open?.kind === "pr" ? open.words?.map(({ text }) => text) : open?.options, open?.request?.key, sentAnswers.get(open?.id),
    findElement("ship-links").offsetHeight,
  ];
  pauseClicks("card", buttons);
  const briefing = findEntryBriefing(entry);
  const content = view.day ? [view.day, countKinds(fleet.messages)] : [
    fleet.paired, entry, view.ended, entry?.ships.map(findShip), briefing, [...shownReports], [...shownTexts],
    open, listed, waiting, ship?.listening, open?.kind === "pr" && ship?.state, notices[open?.id], sentAnswers.get(open?.id),
  ];
  redrawElement("card", content, element => {
    if (view.day) drawDay(view.day, element);
    else drawMissionPage(element, entry);
    foldLongText(element);
  });
  if (top !== undefined && findCardTop() !== top) pauseClicks("card", buttons, true);
}

// Refresh

const findOrdersSession = () => view.talking || view.open?.session_id || (!view.day && findShownMission()?.lead) || null;

function drawBridge() {
  // Nothing behind settings is drawn, since a report the page draws counts as read.
  if (!view.settings) chooseCard();
  // What this draw changes can slide the card under the pointer: a report folding under it, or a new row above it on a phone.
  const top = findCardTop();
  const calls = (countKinds(fleet.messages).find(([kind]) => kind === "hail")?.[1] || 0) + fleet.messages.filter(message => checkUpdate(message) || message.fixes_used || message.comments_held).length;
  const shown = listMissions().filter(({ key }) => key !== STEPS_KEY && key !== ENDED_KEY);
  const counts = describeCounts(countKinds(fleet.messages)), ships = new Set(shown.flatMap(entry => entry.ships)).size;
  const size = `${ships} ${ships === 1 ? "ship" : "ships"} on ${shown.length} ${shown.length === 1 ? "mission" : "missions"}.`;
  document.title = calls ? `(${calls}) Bridge` : "Bridge";
  findElement("summary").textContent = fleet.paired ? `${size} ${counts ? `Waiting on you: ${counts}.` : "Nothing waits on you."}` : size;
  for (const id of ["today", "new-mission", "open-settings"]) findElement(id).hidden = !fleet.paired;
  findElement("today").setAttribute("aria-pressed", String(Boolean(view.day)));
  drawStrip();
  drawMentions();
  drawSettings();
  if (view.settings) return;
  drawLinks();
  drawInbox();
  drawReader(top);
  updateAges();
}

/** Takes in the fleet the page just read; `shown` is the mission the reader was on before. A card you clicked stays readable once settled elsewhere. */
function followFleet(shown) {
  if (view.talking && !(fleet.paired && findShip(view.talking))) view.talking = null;
  // A ship that joins a mission takes you along to it.
  const moved = view.mission?.startsWith("s") && findShip(view.mission.slice(1))?.mission;
  if (moved) view.mission = `m${moved}`;
  if (view.mission && !listMissions().some(({ key }) => key === view.mission)) view.mission = null;
  if (!fleet.paired) Object.assign(view, { open: null, settings: null });
  view.open = findWaiting(view.open?.id) || view.open;
  for (const message of fleet.messages) if (openedReports.has(message.id)) openedReports.set(message.id, message);
  if (!view.settings && view.open && !checkWaiting(view.open) && (sentAnswers.has(view.open.id) || !view.picked && !checkTyping())) openNextWait(shown, sentAnswers.has(view.open.id));
}

async function refreshBridge() {
  const count = ++refreshCount;
  const nextFleet = await (await callBridge("/api/fleet")).json();
  if (count !== refreshCount) return;
  const shown = findShownMission()?.key;
  returnLostOrders(nextFleet);
  fleet = nextFleet;
  followFleet(shown);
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
findElement("open-settings").addEventListener("click", () => showSettings(!view.settings));
findElement("agent-mentions").addEventListener("click", () => showSettings(true));
addEventListener("keydown", event => event.key === "Escape" && view.settings && !document.querySelector("dialog[open]") && showSettings(false));
window.addEventListener("hashchange", pairBrowser);
pairBrowser().finally(refreshForever);
