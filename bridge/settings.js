const NEAR_PERCENT = 75; // Where Claude's own usage page starts to warn.
const SIGN_IN_COMMANDS = { Claude: "claude auth login", Codex: "codex login" };

// A window past its reset holds what was used before it, until the bridge reads again.
const listCurrentWindows = agent => (agent.windows || []).filter(({ resets_at: at }) => !at || at * 1000 > Date.now());
const listPlanWindows = agent => listCurrentWindows(agent).filter(({ model }) => !model);
const listUsedUp = windows => windows.filter(({ used_percent: used }) => used >= 100);

function formatMoment(seconds) {
  const time = new Date(seconds * 1000), today = time.toDateString() === new Date().toDateString(), near = Math.abs(time - Date.now()) < 6 * 86_400_000;
  const day = today ? {} : near ? { weekday: "short" } : { month: "short", day: "numeric" };
  return time.toLocaleString("en-US", { ...day, hour: "numeric", minute: "2-digit" }).replace(",", "");
}

function describeReset(windows) {
  const resets = windows.map(({ resets_at: at }) => at).filter(Boolean);
  return resets.length ? ` until ${formatMoment(Math.max(...resets))}` : "";
}

/** What the top row says about an agent: nothing while it is fine, or when you never signed in to it. */
function describeMention(agent) {
  const windows = listPlanWindows(agent), usedUp = listUsedUp(windows), most = Math.max(...windows.map(({ used_percent: used }) => used));
  if (agent.problem === "signed out") return agent.read_at ? ["wait", `${agent.name} signed out`] : null;
  if (usedUp.length) return ["bad", `${agent.name} out${describeReset(usedUp)}`];
  return most >= NEAR_PERCENT ? ["wait", `${agent.name} ${most}% used`] : null;
}

function drawMentions() {
  const mentions = fleet.paired ? fleet.agents.map(describeMention).filter(Boolean) : [];
  findElement("agent-mentions").hidden = !mentions.length;
  redrawElement("agent-mentions", mentions, button => mentions.forEach(([tone, text]) => makeElement("b", { class: tone, text }, button)));
}

function describeAgentStatus(agent) {
  const usedUp = listUsedUp(listPlanWindows(agent));
  if (agent.problem === "signed out") return agent.read_at ? ["wait", "Signed out"] : ["hint", "Not signed in yet"];
  if (agent.problem) return ["hint", agent.problem === "missing" ? "Not found" : "Usage not read"];
  if (!listPlanWindows(agent).length) return ["hint", "Reading its usage"];
  return usedUp.length ? ["bad", `Out${describeReset(usedUp)}`] : ["good", "Signed in"];
}

const nameWindow = minutes => ({ 300: "5 hours", 10080: "Week" })[minutes] || (minutes % 1440 ? `${Math.round(minutes / 60)} hours` : `${minutes / 1440} days`);

function drawWindow({ minutes, used_percent: used, resets_at: at }, parent) {
  const tone = used >= 100 ? "bad" : used >= NEAR_PERCENT ? "wait" : "", box = makeElement("div", { class: "window" }, parent), name = nameWindow(minutes);
  const head = makeElement("div", { class: "window-head" }, box);
  makeElement("span", { text: name }, head);
  makeElement("b", { class: tone, text: `${used}% used` }, head);
  makeElement("i", { style: { width: `${Math.min(used, 100)}%` } }, makeElement("div", { class: `meter ${tone}`, role: "img", "aria-label": `${used}% of ${name} used` }, box));
  if (at) makeElement("small", { text: `Resets ${formatMoment(at)}` }, box);
}

function drawAgentUsage(agent, parent) {
  const command = SIGN_IN_COMMANDS[agent.name], program = agent.name.toLowerCase();
  if (agent.problem === "signed out") {
    const line = makeElement("div", { class: "sign-in" }, parent);
    makeElement("span", { class: "hint", text: "To sign in, run" }, line);
    makeElement("code", { text: command }, line);
    const copy = makeButton("Copy", async () => { await navigator.clipboard.writeText(command); copy.textContent = "Copied"; }, { "aria-label": `Copy ${command}` }, line);
  } else if (agent.problem) {
    const problem = agent.problem === "missing" ? `Its usage couldn't be read: ${program} isn't on the bridge's PATH.`
      : agent.read_at ? `Its usage hasn't been read since ${formatMoment(agent.read_at)}.` : "Its usage couldn't be read.";
    makeElement("p", { class: "hint", text: `${problem} The bridge tries again every 5 minutes.` }, parent);
  }
  const windows = makeElement("div", { class: "windows" }, parent);
  for (const each of listPlanWindows(agent)) drawWindow(each, windows);
  for (const each of listUsedUp(listCurrentWindows(agent)).filter(({ model }) => model)) {
    makeElement("p", { class: "wait", text: `${each.model}'s own weekly limit is used up${describeReset([each])}.` }, parent);
  }
}

function drawAgents(parent) {
  const part = makeElement("section", { class: "settings-part" }, parent);
  makeElement("h3", { text: "Agents" }, part);
  makeElement("p", { class: "hint", text: "How much of each plan you have used. The bridge reads it every 5 minutes." }, part);
  const list = makeElement("ul", { class: "agents" }, part);
  for (const agent of fleet.agents) {
    const row = makeElement("li", { class: "agent" }, list), [tone, status] = describeAgentStatus(agent), who = makeElement("span", { class: "who" }, row);
    makeElement("b", { text: agent.name }, who);
    makeElement("span", { class: tone, text: status }, who);
    drawAgentUsage(agent, makeElement("div", { class: "usage" }, row));
  }
}

async function saveCloneFolder(typed) {
  const settings = view.settings;
  Object.assign(settings, { typed, notice: "" });
  const response = await callBridge("/api/settings/clone-folder", { folder: typed }).catch(() => null);
  if (!response?.ok) settings.notice = response ? await response.text() : "The bridge didn't answer, so nothing was saved.";
  settings.saved = Boolean(response?.ok);
  // What you typed since stays in the field.
  if (settings.saved && settings.typed === typed) settings.typed = null;
  drawBridge();
  if (settings.saved) await refreshBridge();
}

function drawCloneFolder(parent) {
  const { typed, notice, saved } = view.settings, { folder, exists, parents } = fleet.clone_folder, part = makeElement("section", { class: "settings-part" }, parent);
  makeElement("h3", { text: "Clone folder" }, part);
  makeElement("p", { class: "hint", text: "When a mission needs a repo that isn't on this Mac, the bridge clones it into this folder. Repos already on this Mac stay where they are." }, part);
  const line = makeElement("div", { class: "folder-line" }, part);
  const input = makeElement("input", { type: "text", "aria-label": "Clone folder", autocomplete: "off", spellcheck: "false", "data-field": "clone-folder" }, line);
  input.value = typed ?? folder;
  const save = makeButton("Save", () => saveCloneFolder(input.value), { "data-field": "save-folder" }, line);
  save.disabled = input.value === folder;
  input.addEventListener("input", () => { view.settings.typed = input.value; save.disabled = input.value === folder; });
  input.addEventListener("keydown", event => event.key === "Enter" && saveCloneFolder(input.value));
  if (notice) makeElement("p", { class: "form-error", role: "alert", text: notice }, part);
  else if (!exists) makeElement("p", { class: "wait", role: "status", text: `${saved ? "Saved. " : ""}${folder} doesn't exist yet. The bridge makes it when it clones the first repo.` }, part);
  else if (saved) makeElement("p", { class: "good", role: "status", text: "Saved." }, part);
  const example = makeElement("p", { class: "folder-example hint", text: "For example, acme/web goes to " }, part);
  makeElement("code", { text: `${folder}/web` }, example);
  if (!parents.length) return;
  makeElement("p", { class: "hint", text: "Folders that hold your clones now:" }, part);
  const folders = makeElement("div", { class: "folders" }, part);
  for (const each of parents) {
    const button = makeButton(`${each.folder} `, () => saveCloneFolder(each.folder), { "data-field": `folder ${each.folder}` }, folders);
    makeElement("small", { text: `${each.clones} ${each.clones === 1 ? "repo" : "repos"}` }, button);
  }
}

function drawSettings() {
  const shown = Boolean(view.settings);
  findElement("open-settings").setAttribute("aria-pressed", String(shown));
  findElement("settings").hidden = !shown;
  document.querySelector("main").hidden = shown;
  if (!shown) return;
  // What you type is left out, so a letter never draws the field again.
  const { notice, saved } = view.settings;
  redrawElement("settings", [fleet.agents.map(agent => [agent.name, agent.problem, agent.read_at, listCurrentWindows(agent), describeAgentStatus(agent)]), fleet.clone_folder, notice, saved, view.settings.opened], container => {
    const bar = makeElement("div", { class: "settings-bar" }, container);
    makeElement("h2", { text: "Settings" }, bar);
    makeButton("Close", () => showSettings(false), { "data-field": "close-settings" }, bar);
    const columns = makeElement("div", { class: "settings-columns" }, container);
    drawAgents(columns);
    drawCloneFolder(columns);
  });
}

function showSettings(shown) {
  if (shown && view.settings) return;
  view.settings = shown ? { typed: null, notice: "", saved: false, opened: Date.now() } : null;
  drawBridge();
  if (!shown) refreshConversation().then(loadEarlierLines);
}
