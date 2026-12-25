const drafts = {};
const sentAnswers = new Map();
const notices = {};
const DISMISS_TITLES = {
  hail: "Take it off the bridge. It stays open in the terminal.",
  step: "You won't do it. A session that files it again is told so, and it stays off the bridge.",
  dock: "Take it off the bridge. The pull request stays open.",
};

async function sendAnswer(hail, answer) {
  const { key } = hail.request;
  sentAnswers.set(hail.id, key);
  drawBridge();
  const response = await callBridge(`/api/answers/${key}`, answer).catch(() => null);
  if (!response?.ok) {
    sentAnswers.delete(hail.id);
    notices[hail.id] = !response ? "Your answer didn't reach the bridge. Send it again."
      : response.status === 409 ? "This was already answered, or the ship stopped waiting for it."
      : "The bridge refused that answer.";
    drawBridge();
  }
  refreshBridge();
}

/** One message as a block. Only a message that still waits on you gets buttons that change it. */
function drawMessage(message, parent) {
  const waiting = checkWaiting(message);
  const card = makeElement("article", { class: "message", style: { "--kind": `var(--${findKind(message)})` } }, parent);
  const actions = makeElement("div", { class: "actions" });
  if (message.kind === "pr") drawPullRequest(card, actions, message);
  else if (message.kind === "report") drawReports(card, actions, message, waiting);
  else if (message.kind === "step") drawStep(card, actions, message, waiting);
  else drawHail(card, actions, message, waiting);
  if (waiting && message.kind !== "report") {
    makeButton("Dismiss", () => clearMessages([message], "Dismissed."), { title: DISMISS_TITLES[findKind(message)], "data-field": `dismiss ${message.id}` }, actions);
  }
  if (!waiting) makeElement("p", { class: "hint", text: describeOutcome(message) }, card);
  if (!view.talking && findShip(message.session_id)) {
    makeButton("Open the conversation", () => openConversation(message.session_id), { "data-field": "talk" }, actions);
  }
  if (actions.childElementCount) card.appendChild(actions);
}

function describeOutcome(message) {
  if (message.kind === "step") return "Done, dismissed or closed by a session, so it left the list.";
  if (!findShip(message.session_id)) return "This ship left, so its messages left the list.";
  return message.kind === "report" ? "Read, so it left the list." : "Answered or closed, so it left the list.";
}

function drawPullRequest(card, actions, pullRequest) {
  makeElement("h2", { text: pullRequest.title }, card);
  if (checkWaiting(pullRequest) && findShip(pullRequest.session_id).state === "underway") {
    makeElement("p", { class: "hint", text: "Its ship is still working on something else." }, card);
  }
  drawPullRequestDetails(pullRequest, card);
  drawGitHubLink(pullRequest, actions, { class: "primary" });
}

// Steps

/** Shows a step's text with a button that copies each command and address, exactly as it is shown. */
function drawStepText(title, text, card) {
  const section = makeElement("section", { class: "step" }, card);
  makeElement("h3", { text: title }, section);
  const line = makeElement("p", {}, section);
  revealHiddenCharacters(text).split(/(`[^`\n]+`|https?:\/\/[^\s`]*[^\s`.,;:!?)\]'"])/).forEach((part, index) => {
    if (index % 2 === 0) return line.append(part);
    const written = part.replaceAll("`", ""), address = /^https?:\/\//i.test(written) && URL.canParse(written) && new URL(written);
    // A lookalike letter or a tab can make an address read as another site, so that one shows as the browser opens it.
    const copied = address && !written.toLowerCase().startsWith(`${address.protocol}//${address.host}`) ? address.href : written;
    const item = makeElement("span", { class: "copied" }, line), code = makeElement("code", {}, item);
    if (address) makeElement("a", { href: copied, target: "_blank", rel: "noopener noreferrer", text: copied }, code);
    else code.append(copied);
    const copy = makeButton("Copy", async () => {
      await navigator.clipboard.writeText(copied);
      copy.textContent = copy.ariaLabel = "Copied";
    }, { "aria-label": `Copy ${copied}` }, item);
  });
}

function drawStep(card, actions, step, waiting) {
  makeElement("h2", { text: revealHiddenCharacters(step.title) }, card);
  drawStepText("How", step.options.how, card);
  drawStepText("What you should see after", step.options.check, card);
  if (!waiting) return;
  const line = makeElement("p", { class: "waiters" }, card);
  line.append("Waiting: ");
  step.waiters.forEach((waiter, index) => {
    if (index) line.append(", ");
    makeElement("span", { text: waiter.running ? waiter.ship : `${waiter.ship} (left)`, "data-left": !waiter.running && "" }, line);
  });
  makeElement("p", { class: "hint", text: describeChecks(step.waiters) }, card);
  makeButton("Done", () => finishStep(step), { class: "primary", "data-field": `done ${step.id}` }, actions);
}

function describeChecks(waiters) {
  const names = test => waiters.filter(test).map(waiter => waiter.ship), checking = names(waiter => waiter.listening);
  const busy = names(waiter => waiter.running && !waiter.listening), left = names(waiter => !waiter.running);
  return [
    checking.length ? `When you press Done, ${listNames(checking)} ${checking.length === 1 ? "gets an order" : "get orders"} to check it.` : "Nobody checks it when you press Done.",
    busy.length && `${listNames(busy)} can't take orders right now.`,
    left.length && `${listNames(left)} ${left.length === 1 ? "has" : "have"} left.`,
  ].filter(Boolean).join(" ");
}

// Reports

function drawReports(card, actions, report, waiting) {
  const briefing = findBriefing(report.session_id), group = findReportGroup(report.session_id);
  const matchReportScope = ({ session_id }) => (view.session ? session_id === view.session : findReportGroup(session_id) === group);
  const open = fleet.messages.filter(message => message.kind === "report" && matchReportScope(message));
  const known = [...open, ...openedReports.values()].filter(matchReportScope);
  const reports = [...new Map([...(briefing ? listBriefingReports(briefing) : []), ...known].map(item => [item.id, item])).values()].sort((a, b) => b.id - a.id);
  const listed = view.session ? reports.filter(({ id }) => shownReports.has(id)) : reports;
  if (briefing) drawBriefing(briefing, card);
  if (reports.length === 1) makeElement("div", { class: "said" }, card).appendChild(formatText(report.text));
  else {
    const source = findMission(findShip(report.session_id)?.mission)?.name || findShip(report.session_id)?.name || "a ship that left";
    const from = briefing ? "today, newest first" : `from ${source}`;
    makeElement(briefing ? "h3" : "h2", { text: view.session ? `${listed.length} of ${reports.length} reports open` : `${reports.length} reports ${from}` }, card);
    if (view.session) makeElement("p", { class: "hint", text: "Pick another in the list and it opens here too." }, card);
    const list = makeElement("div", { class: "reports" }, card);
    for (const item of listed) drawReport(item, list);
  }
  if (open.length) {
    const label = open.length === 1 ? "Mark read" : `Mark all ${open.length} read`;
    makeButton(label, () => markReportsRead(open), { class: "primary", "data-field": "mark-read" }, actions);
  }
  if (reports.length > 1 && waiting) {
    const all = reports.every(({ id }) => shownReports.has(id));
    makeButton(all ? "Close all" : "Open all", () => {
      for (const item of reports) showReport(item, !all);
      drawBridge();
    }, { "data-field": "open-all" }, actions);
  }
}

function drawReport(report, parent) {
  const shown = shownReports.has(report.id);
  const block = makeElement("article", { "data-open": shown && "", "data-report": report.id }, parent);
  const toggle = makeButton(undefined, () => { showReport(report, !shown); drawBridge(); }, {
    "aria-expanded": String(shown), "aria-label": report.title, "data-field": `report ${report.id}`,
  }, block);
  makeElement("span", { class: "sign", text: shown ? "-" : "+" }, toggle);
  const text = makeElement("span", { class: "report-title" }, toggle), ship = findShip(report.session_id);
  if (ship?.mission) text.append(`${ship.name}: `);
  if (!shown) {
    makeElement("b", { text: report.title }, text);
    text.append(` ${report.preview}`);
  }
  makeAge(report.created_at, toggle, { "data-past": "" });
  if (shown) makeElement("div", { class: "said" }, block).appendChild(formatText(report.text));
}

// Briefings

const findMissionBriefing = mission => fleet.briefings.find(briefing => briefing.mission === mission);
const findBriefing = session => {
  const mission = findShip(session)?.mission;
  return mission ? findMissionBriefing(mission) : fleet.briefings.find(briefing => briefing.session_id === session);
};
const listNewReports = briefing => briefing.reports.filter(({ created_at }) => created_at > briefing.covered_until);
// Zoomed to a ship on a mission, the mission's briefing lists only that ship's reports; a ship that exited keeps its reports in the mission's.
const listBriefingReports = briefing => briefing.reports.filter(({ session_id }) => !view.session || session_id === view.session);
const formatClock = seconds => new Date(seconds * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
const askedBriefings = new Map();

/** Asks the bridge to take the reports newer than the ship's or its mission's briefing in now, once for each newest report. */
function refreshBriefing(session) {
  const briefing = findBriefing(session), newest = Math.max(0, ...(briefing ? listNewReports(briefing).map(({ created_at }) => created_at) : []));
  const path = briefing?.mission ? `missions/${briefing.mission}` : `ships/${session}`;
  if (!newest || askedBriefings.get(path) >= newest) return;
  askedBriefings.set(path, newest);
  callBridge(`/api/${path}/briefing`, {}).catch(() => null);
}

function drawBriefing(briefing, parent) {
  const ships = briefing.mission ? findMission(briefing.mission)?.ships || [] : [briefing.session_id];
  const block = makeElement("section", { class: "briefing", "data-field": "briefing" }, parent);
  const unread = briefing.reports.filter(({ read }) => !read).length, fresh = listNewReports(briefing).length;
  const newReports = `${fresh} new ${fresh === 1 ? "report" : "reports"}`;
  makeElement("h2", { text: `Briefing of ${briefing.reports.length} reports today${unread ? `, ${unread} since you looked` : ""}` }, block);
  if (briefing.error) {
    makeElement("p", { class: "hint", text: `Not updated since ${formatClock(briefing.written_at)}: ${briefing.error.replace(/\.$/, "")}. It's tried again at the next update.` }, block);
  } else if (fresh) makeElement("p", { class: "hint", text: briefing.updating ? `Updating with ${newReports}.` : `It takes in ${newReports} at the next update.` }, block);
  const text = briefing.text.replace(/^[#*\s]*(Since you last looked|Where it stands)[:*\s]*$/gim, "### $1");
  makeElement("div", { class: "said" }, block).appendChild(formatText(text));
  const waits = fleet.messages.filter(message => message.kind !== "report" && ships.some(session => checkShipMessage(message, session)));
  if (!waits.length) return;
  makeElement("h3", { text: "Waits on you" }, block);
  const list = makeElement("ul", {}, block);
  for (const message of waits) makeButton(message.title, () => openMessage(message), { "data-field": `waits ${message.id}` }, makeElement("li", {}, list));
}

// The day's summary

function drawDay(day, parent) {
  const card = makeElement("article", { class: "message", "data-field": "day" }, parent);
  makeElement("h2", { text: "Today" }, card);
  if (day.loading) {
    makeElement("p", { class: "hint", text: "Writing today's summary from the fleet log and each ship's briefing." }, card);
    return;
  }
  if (day.text) makeElement("div", { class: "said" }, card).appendChild(formatText(day.text));
  if (day.error) makeElement("p", { class: "hint", text: `The summary couldn't be written: ${day.error.replace(/\.$/, "")}. The lists below come from the fleet log.` }, card);
  const describePull = (pull, item) => {
    item.append(`${pull.ship}: `);
    if (!drawGitHubLink(pull, item, { text: pull.title || pull.url })) item.append(pull.title || pull.url);
  };
  const describeStep = (step, item) => item.append(`${step.text}, ${describePlace(step.repo)}`);
  for (const [title, items, describe] of [
    ["Merged", day.merged, describePull], ["Closed without merging", day.closed, describePull],
    ["Steps done", day.steps_done, describeStep], ["Steps still open", day.steps_open, describeStep],
  ]) {
    if (!items.length) continue;
    makeElement("h3", { text: title }, card);
    const list = makeElement("ul", {}, card);
    for (const item of items) describe(item, makeElement("li", {}, list));
  }
  const counts = describeCounts(countKinds(fleet.messages));
  makeElement("p", { class: "hint", text: counts ? `Waiting on you now: ${counts}.` : "Nothing waits on you now." }, card);
}

// Hails

function drawHail(card, actions, hail, waiting) {
  if (waiting && hail.request && sentAnswers.get(hail.id) === hail.request.key) {
    makeElement("h2", { text: hail.title }, card);
    makeElement("p", { class: "hint", text: "Sent. Waiting for the ship to take your answer." }, card);
    return;
  }
  if (waiting && hail.request && hail.kind === "picker") drawPicker(card, actions, hail);
  else if (waiting && hail.request) drawPermission(card, actions, hail);
  else drawUnanswerableHail(card, hail, waiting);
  if (notices[hail.id]) makeElement("p", { class: "hint", text: notices[hail.id] }, card);
}

function drawUnanswerableHail(card, hail, waiting) {
  if (hail.kind === "picker" && hail.options) {
    for (const item of hail.options) {
      const block = drawQuestion(item, card), list = makeElement("ul", {}, block);
      for (const label of item.options) makeElement("li", { text: label }, list);
    }
  } else {
    makeElement("h2", { text: hail.title }, card);
    if (hail.text.trim() !== hail.title) makeElement("div", { class: "said" }, card).appendChild(formatText(hail.text));
  }
  if (!waiting) return;
  const place = findShip(hail.session_id).listening ? "in the box below" : "in the terminal";
  makeElement("p", {
    class: "hint",
    text: hail.kind === "question" ? `This ship ended its turn on a question. Answer it ${place}.` : "Answer it in the terminal: the ship isn't waiting on the bridge for this one.",
  }, card);
}

/** Spells out characters that are invisible, look like a space or reorder the text around them: a command could read as another one. */
function revealHiddenCharacters(text) {
  return text.replace(/(?![\n\t ])[\p{C}\p{Z}\p{Default_Ignorable_Code_Point}⠀]/gu, character => `\\u{${character.codePointAt(0).toString(16)}}`);
}

function drawPermission(card, actions, hail) {
  const { tool_name: tool, tool_input: input } = hail.request;
  makeElement("h2", { text: `Allow ${tool}?` }, card);
  if (input.description) makeElement("p", { text: String(input.description) }, card);
  const { command, description, ...settings } = input;
  const detail = tool === "Bash" && typeof command === "string"
    ? command + (Object.keys(settings).length ? `\n${JSON.stringify(settings, null, 2)}` : "")
    : JSON.stringify(input, null, 2);
  makeElement("pre", { class: "request", text: revealHiddenCharacters(detail) }, card);
  makeButton("Allow", () => sendAnswer(hail, { behavior: "allow" }), { class: "primary", "data-field": `allow ${hail.id}` }, actions);
  makeButton("Deny", () => sendAnswer(hail, { behavior: "deny" }), { "data-field": `deny ${hail.id}` }, actions);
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

function drawQuestion(item, parent) {
  const block = makeElement("section", { class: "question" }, parent);
  if (item.header) makeElement("h3", { text: item.header }, block);
  makeElement("p", { text: item.question + (item.multiSelect ? " (pick any)" : "") }, block);
  return block;
}

function drawPicker(card, actions, hail) {
  const draft = drafts[hail.request.key] ||= {};
  const sendAnswers = () => { if (composeAnswers(hail)) sendAnswer(hail, { answers: composeAnswers(hail) }); };
  const send = makeButton("Send", sendAnswers, { class: "primary", "data-field": `send ${hail.id}` }, actions);
  for (const item of hail.request.tool_input.questions || []) {
    const state = draft[item.question] ||= { chosen: [], typed: "" };
    const block = drawQuestion(item, card), choices = makeElement("div", { class: "options" }, block);
    const options = (item.options || []).map(option => {
      const button = makeButton(undefined, () => {
        const chosen = state.chosen.includes(option.label);
        if (item.multiSelect) state.chosen = chosen ? state.chosen.filter(label => label !== option.label) : [...state.chosen, option.label];
        else state.chosen = chosen ? [] : [option.label];
        updatePicker();
      }, { class: "option", "data-field": `${hail.id} ${item.question} ${option.label}` }, choices);
      makeElement("b", { text: option.label }, button);
      if (option.description) makeElement("small", { text: option.description }, button);
      return [option.label, button];
    });
    const typed = makeElement("textarea", {
      class: "typed", rows: 1, "aria-label": `Your own answer: ${item.question}`, "data-field": `${hail.id} ${item.question}`,
      placeholder: item.multiSelect ? "Add your own answer, or a question" : "Or type your own answer, or a question",
    }, block);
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
    state.update = updatePicker;
  }
  Object.values(draft).forEach(state => state.update());
}
