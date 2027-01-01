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
  else if (message.kind === "report") drawReply(card, actions, message, waiting);
  else if (message.kind === "step") drawStep(card, actions, message, waiting);
  else if (message.kind === "worker") drawWorkerRequest(card, actions, message, waiting);
  else if (message.kind === "refusal") drawRefusal(card, message, waiting);
  else drawHail(card, actions, message, waiting);
  if (waiting && !["worker", "report"].includes(message.kind)) {
    makeButton("Dismiss", () => clearMessages([message], "Dismissed."), { title: DISMISS_TITLES[findKind(message)], "data-field": `dismiss ${message.id}` }, actions);
  }
  if (!waiting) makeElement("p", { class: "hint", text: describeOutcome(message) }, card);
  if (!view.talking && findShip(message.session_id)) {
    makeButton("Open the conversation", () => openConversation(message.session_id), { "data-field": "talk" }, actions);
  }
  if (actions.childElementCount) card.appendChild(actions);
}

function describeOutcome(message) {
  if (message.kind === "report") return "Read, so it left the list.";
  if (message.kind === "step") return "Done, dismissed or closed by a session, so it left the list.";
  if (!findShip(message.session_id)) return "This ship left, so its messages left the list.";
  return "Answered or closed, so it left the list.";
}

function drawPullRequest(card, actions, pullRequest) {
  makeElement("h2", { text: pullRequest.title }, card);
  if (checkWaiting(pullRequest) && findShip(pullRequest.session_id)?.state === "underway") {
    makeElement("p", { class: "hint", text: "Its ship is still working on something else." }, card);
  }
  drawPullRequestDetails(pullRequest, card);
  drawGitHubLink(pullRequest, actions, { class: "primary" });
}

/** A ship's reply to an order you typed on the bridge, or its update to a pull request, which stays on top until you read it. */
function drawReply(card, actions, reply, waiting) {
  const { order, after, fix, pull_requests: urls = [] } = reply.options || {};
  const numbers = urls.map(url => url.split("/").pop());
  const fixed = fix && [fix.failed.length && `its checks failed: ${fix.failed.join(", ")}`, fix.base && `it conflicted with ${fix.base}`, fix.commenters?.length && `${listNames(fix.commenters)} commented`].filter(Boolean).join(", and ");
  const updated = `Update to ${numbers.length === 1 ? "PR" : "PRs"} ${listNames(numbers)}${fixed ? ` after ${fixed}` : after ? ` after: ${after}` : ""}`;
  if (order || urls.length) makeElement("p", { class: "kicker", text: order ? `Reply to your order: ${order}` : updated }, card);
  makeElement("div", { class: "said", "data-fold": `report ${reply.id}` }, card).appendChild(formatText(reply.text));
  const facts = urls.length && makeElement("div", { class: "pr-facts" }, card);
  for (const [at, url] of urls.entries()) {
    const pullRequest = listPullRequests().find(message => message.url === url);
    if (pullRequest) drawPullRequestState(pullRequest, facts, label => urls.length > 1 ? `PR ${numbers[at]}: ${label}` : label);
    const link = drawGitHubLink({ url }, actions, { class: "primary", text: urls.length > 1 ? `Open PR ${numbers[at]} on GitHub` : "Open on GitHub" });
    // An update asks you to look at the pull request again, so opening it is reading it; a reply waits for Got it.
    if (link && waiting && !order) link.addEventListener("click", () => clearMessages([reply], "Read."));
  }
  if (waiting) makeButton("Got it", () => clearMessages([reply], "Read."), { class: urls.length ? "" : "primary", "data-field": `got ${reply.id}` }, actions);
}

// Steps

/** The text before "1." and then each numbered part. A text without a second part stays whole. */
function splitNumberedParts(text) {
  const parts = [];
  let start = 0;
  for (const match of text.matchAll(/```[^]*?```|`[^`\n]+`|(?:^|\s)(\d+)\.\s+/g)) {
    if (Number(match[1]) !== parts.length + 1) continue;
    parts.push(text.slice(start, match.index).trim());
    start = match.index + match[0].length;
  }
  return parts.length > 1 ? [...parts, text.slice(start)] : [text];
}

/** Shows a step's text, its numbered parts as a list, and under it each pull request in `listed` that has no link in it, such as one in a command. */
function drawStepText(title, text, card, listed = []) {
  const section = makeElement("section", { class: "step" }, card);
  makeElement("h3", { text: title }, section);
  const [before, ...parts] = splitNumberedParts(revealHiddenCharacters(text));
  if (before) drawStepLine(before, makeElement("p", {}, section), listed);
  const list = parts.length && makeElement("ol", {}, section);
  for (const part of parts) drawStepLine(part, makeElement("li", {}, list), listed);
  const linked = [...section.querySelectorAll("a")].map(({ href }) => findPullRequestAddress(href));
  for (const { url } of listed.filter(each => !linked.includes(each.url))) drawStepLine(url, makeElement("p", {}, section), listed);
}

const findPullRequestAddress = address => address.match(/^https:\/\/github\.com\/[\w.-]+\/[\w.-]+\/pull\/\d+/)?.[0];

/** Shows an address as a link, a command as text you click to copy, and a ``` block as text with one Copy button. */
function drawStepLine(text, line, listed) {
  text.split(/(\s*```[^]*?```\s*|`[^`\n]+`|https?:\/\/[^\s`]*[^\s`.,;:!?)\]'"])/).forEach((part, index) => {
    if (index % 2 === 0) return line.append(part);
    const block = part.match(/```(?:\w*\n)?([^]*?)```/);
    if (block) {
      const written = block[1].trim(), frame = makeElement("div", { class: "paste" }, line);
      makeElement("pre", { text: written }, frame);
      const copy = makeButton("Copy", async () => {
        await navigator.clipboard.writeText(written);
        copy.textContent = "Copied";
      }, {}, frame);
      return;
    }
    const written = part.replaceAll("`", ""), address = /^https?:\/\//i.test(written) && URL.canParse(written) && new URL(written);
    if (address) {
      const pullRequest = written.match(/^https:\/\/github\.com\/[\w.-]+\/([\w.-]+)\/pull\/(\d+)$/);
      // A lookalike letter or a tab can make an address read as another site, so that one shows as the browser opens it.
      const href = written.toLowerCase().startsWith(`${address.protocol}//${address.host}`) ? written : address.href;
      makeElement("a", { href, target: "_blank", rel: "noopener noreferrer", text: pullRequest ? `${pullRequest[1]}#${pullRequest[2]}` : href }, line);
      const entry = listed.find(({ url }) => url === findPullRequestAddress(href));
      if (entry) drawListedState(entry, line);
      return;
    }
    const command = makeButton(written, async () => {
      await navigator.clipboard.writeText(written);
      command.ariaLabel = "Copied";
    }, { class: "command", title: "Click to copy", "aria-label": `Copy ${written}` }, line);
  });
}

function drawStepEdits(edits, card) {
  const section = makeElement("section", { class: "step-edits", role: "status" }, card);
  for (const edit of edits.toReversed()) {
    const line = makeElement("p", {}, section);
    line.append("Changed ");
    makeAge(edit.edited_at, line, { "data-past": "" });
    line.append(` by ${edit.ship}${edit.reason ? `: ${revealHiddenCharacters(edit.reason)}` : ", which filed it again"}`);
  }
  makeElement("p", { class: "hint", text: "Anything you copied before that is the old text." }, section);
}

function drawStep(card, actions, step, waiting) {
  const labelChangedPart = (title, part) => step.edits.some(({ parts }) => parts.includes(part)) ? `${title} (changed)` : title;
  makeElement("p", { class: "kicker", text: labelChangedPart(`Step ${step.id}`, "title") }, card);
  makeElement("h2", { text: revealHiddenCharacters(step.title) }, card);
  if (step.edits.length) drawStepEdits(step.edits, card);
  drawStepText(labelChangedPart("How", "how"), step.options.how, card, step.pull_requests);
  drawStepText(labelChangedPart("What you should see after", "check"), step.options.check, card);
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
  if (shown) makeElement("div", { class: "said", "data-fold": `report ${report.id}` }, block).appendChild(formatText(report.text));
}

// Briefings

const findMissionBriefing = mission => fleet.briefings.find(briefing => briefing.mission === mission);
const findBriefing = session => {
  const mission = findShip(session)?.mission;
  return mission ? findMissionBriefing(mission) : fleet.briefings.find(briefing => briefing.session_id === session);
};
const listNewReports = briefing => briefing.reports.filter(({ created_at }) => created_at > briefing.covered_until);
const formatClock = seconds => new Date(seconds * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
const askedBriefings = new Map();

/** Asks the bridge to take the reports newer than a briefing in now, once for each newest report. */
function refreshBriefing(briefing) {
  const newest = Math.max(0, ...listNewReports(briefing).map(({ created_at }) => created_at));
  const path = briefing.mission ? `missions/${briefing.mission}` : `ships/${briefing.session_id}`;
  if (!newest || askedBriefings.get(path) >= newest) return;
  askedBriefings.set(path, newest);
  callBridge(`/api/${path}/briefing`, {}).catch(() => null);
}

function drawBriefing(briefing, parent) {
  const block = makeElement("section", { class: "briefing", "data-field": "briefing" }, parent);
  const unread = briefing.reports.filter(({ read }) => !read).length, fresh = listNewReports(briefing).length;
  const newReports = `${fresh} new ${fresh === 1 ? "report" : "reports"}`;
  makeElement("h2", { text: `Briefing of ${briefing.report_count} reports${unread ? `, ${unread} since you looked` : ""}` }, block);
  if (briefing.error) {
    makeElement("p", { class: "hint", text: `Not updated since ${formatClock(briefing.written_at)}: ${briefing.error.replace(/\.$/, "")}. It's tried again at the next update.` }, block);
  } else if (fresh) makeElement("p", { class: "hint", text: briefing.updating ? `Updating with ${newReports}.` : `It takes in ${newReports} at the next update.` }, block);
  const said = makeElement("div", { class: "said" }, block);
  makeElement("h3", { text: "Your directions" }, said);
  for (const status of new Set(briefing.directions.map(({ status }) => status))) drawDirections(briefing, status, said);
  makeElement("h3", { text: "Where it stands" }, said);
  said.appendChild(formatText(briefing.stands));
}

const FOLDED_STATUSES = ["Done", "Answered"];
const FOLDS_KEY = "briefingFolds";
const readFolds = () => JSON.parse(localStorage.getItem(FOLDS_KEY) || "{}");

function drawDirections(briefing, status, parent) {
  const directions = briefing.directions.filter(direction => direction.status === status);
  const group = makeElement("details", { open: (readFolds()[status] ?? !FOLDED_STATUSES.includes(status)) && "" }, parent);
  makeElement("summary", { text: `${status} (${directions.length})` }, group);
  group.appendChild(formatText(directions.map(({ text }) => `- ${text}`).join("\n")));
  group.addEventListener("toggle", () => localStorage.setItem(FOLDS_KEY, JSON.stringify({ ...readFolds(), [status]: group.open })));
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
  const describeStep = (step, item) => item.append(`Step ${step.id}: ${step.text}, ${describePlace(step.repo)}`);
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

// Worker requests

function drawWorkerRequest(card, actions, request, waiting) {
  makeElement("p", { class: "kicker", text: "Worker request" }, card);
  const [first, ...rest] = request.text.trim().split("\n");
  makeElement("h2", { text: first }, card);
  if (rest.length) makeElement("div", { class: "said", "data-fold": `worker ${request.id}` }, card).appendChild(formatText(rest.join("\n")));
  if (!waiting) return;
  const lead = findShip(request.session_id)?.name || "The lead";
  makeElement("p", { class: "hint", text: `${lead} asks for a worker at ${request.repo}. It waits for you, since ${request.options.reason}.` }, card);
  if (request.options.error) drawStartError(request.options.error, makeElement("p", { class: "form-error", role: "alert" }, card));
  makeButton("Start", () => answerWorkerRequest(request, "start"), { class: "primary", "data-field": `start ${request.id}` }, actions);
  makeButton("Decline", () => answerWorkerRequest(request, "decline"), { "data-field": `decline ${request.id}` }, actions);
}

// Hails

function drawHail(card, actions, hail, waiting) {
  if (waiting && hail.request && sentAnswers.get(hail.id) === hail.request.key) {
    makeElement("h2", { text: hail.title }, card);
    makeElement("p", { class: "hint", text: "Sent. Waiting for the ship to take your answer." }, card);
    return;
  }
  drawQuestionChanges(hail, card);
  if (waiting && hail.request && hail.kind === "picker") drawPicker(card, actions, hail);
  else if (waiting && hail.request) drawPermission(card, actions, hail);
  else drawUnanswerableHail(card, hail, waiting);
  if (notices[hail.id]) makeElement("p", { class: "hint", text: notices[hail.id] }, card);
}

function drawQuestionChanges(hail, card) {
  for (const change of hail.changes) {
    const line = makeElement("p", { class: "changed", text: `${change.pull_request}: ${change.text}, ` }, card);
    makeAge(change.at, line, { "data-past": "" });
  }
}

function drawUnanswerableHail(card, hail, waiting) {
  if (hail.kind === "picker" && hail.options) {
    drawExplanation(hail, card);
    for (const item of hail.options) {
      const block = drawQuestion(item, card), list = makeElement("ul", {}, block);
      for (const label of item.options) makeElement("li", { text: label }, list);
    }
  } else {
    makeElement("h2", { text: hail.title }, card);
    if (hail.text.trim() !== hail.title) makeElement("div", { class: "said", "data-fold": `hail ${hail.id}` }, card).appendChild(formatText(hail.text));
  }
  if (!waiting) return;
  const place = findShip(hail.session_id).listening ? "in the box below" : "in the terminal";
  makeElement("p", {
    class: "hint",
    text: hail.kind === "question" ? `This ship ended its turn on a question. Answer it ${place}.` : "Answer it in the terminal: the ship isn't waiting on the bridge for this one.",
  }, card);
}

function drawRefusal(card, refusal, waiting) {
  makeElement("p", { class: "kicker", text: "Refused by auto mode" }, card);
  makeElement("h2", { text: revealHiddenCharacters(refusal.options.call) }, card);
  if (refusal.options.reason) makeElement("p", { text: `Reason: ${refusal.options.reason}` }, card);
  if (!waiting) return;
  const ship = findShip(refusal.session_id);
  const terminal = ship.session_kind === "background" ? `its session, which claude attach ${ship.session_id.slice(0, 8)} opens in a terminal` : "its terminal";
  makeElement("p", { class: "hint", text: `Allow it with /permissions in ${terminal}, or ${ship.listening ? `send ${ship.name} an order below` : "answer it there"}.` }, card);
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
    const { chosen, typed, pictures } = drafts[hail.request.key][item.question];
    const own = typed.trim();
    const picked = item.multiSelect ? [...chosen, own].filter(Boolean).join(", ") : own || chosen[0];
    const answer = [picked, describePictures(pictures)].filter(Boolean).join("\n\n");
    if (!answer) return null;
    answers[item.question] = answer;
  }
  return answers;
}

function drawExplanation(hail, card) {
  // The conversation shows this text just above its hails.
  if (!hail.explanation || view.talking) return;
  makeElement("div", { class: "said", "data-fold": `hail ${hail.id}` }, card).appendChild(formatText(hail.explanation));
}

function drawQuestion(item, parent) {
  const block = makeElement("section", { class: "question" }, parent);
  if (item.header) makeElement("h3", { text: item.header }, block);
  makeElement("p", { text: item.question + (item.multiSelect ? " (pick any)" : "") }, block);
  return block;
}

function drawPicker(card, actions, hail) {
  const draft = drafts[hail.request.key] ||= {};
  const checkSaving = () => Object.values(draft).some(state => state.saving);
  const sendAnswers = () => { if (!checkSaving() && composeAnswers(hail)) sendAnswer(hail, { answers: composeAnswers(hail) }); };
  // The card and the conversation draw the same picker, and neither redraws for what you type.
  const redrawPicker = () => {
    delete drawn.card;
    delete drawn.waiting;
    drawBridge();
  };
  const send = makeButton("Send", sendAnswers, { class: "primary", "data-field": `send ${hail.id}` }, actions);
  drawExplanation(hail, card);
  for (const item of hail.request.tool_input.questions || []) {
    const state = draft[item.question] ||= { chosen: [], typed: "", ...makeTyping() };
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
      placeholder: `${item.multiSelect ? "Add your own answer, or a question" : "Or type your own answer, or a question"}. Paste a screenshot to attach it.`,
    }, block);
    typed.value = state.typed;
    takePictures(typed, state, redrawPicker);
    if (state.notice) makeElement("p", { class: "hint", role: "status", text: state.notice }, block);
    if (state.pictures.length) drawPictures(state.pictures, block, index => {
      state.pictures.splice(index, 1);
      redrawPicker();
    });
    const updatePicker = () => {
      state.typed = typed.value;
      for (const [label, button] of options) button.setAttribute("aria-pressed", state.chosen.includes(label) && (item.multiSelect || !state.typed.trim()));
      send.disabled = checkSaving() || !composeAnswers(hail);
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
