const shipRepo = { picked: [], limit: 1, redraw: () => drawShipForm(), next: () => findElement("ship-what") };
const shipForm = { mission: null, mode: "start", what: "", session: "", pictures: [], notice: "", sending: false, saving: 0 };

function openShipForm(mission) {
  Object.assign(shipForm, { mission, mode: "start", what: "", session: "", pictures: [], notice: "", sending: false });
  Object.assign(shipRepo, { picked: [], searching: false });
  drawShipForm();
  findElement("ship-form").showModal();
  loadRepos(findElement("ship-form"), drawShipForm);
}

/** Why a session can't come: its mission would be left without its lead, or a worker without the lead it reports to. */
function describeBringRefusal(ship, mission) {
  if (ship.runtime === "codex") return "Codex can't be on a mission";
  const led = fleet.missions.find(({ lead }) => lead === ship.session_id);
  if (led) return `leads ${led.name}`;
  if (!ship.worker) return "";
  return mission ? `works for ${findShip(mission.lead)?.name ?? "its lead"}` : "a lead's worker";
}

async function sendShipForm() {
  const { mission, mode, what, session, pictures } = shipForm, [repo] = shipRepo.picked;
  if (mode === "start" ? !repo || !what.trim() : !session) {
    shipForm.notice = mode === "start" ? "Pick a repo and say what it should do." : "Pick a session to bring.";
    drawShipForm();
    return;
  }
  Object.assign(shipForm, { sending: true, notice: "" });
  drawShipForm();
  const body = mode === "start" ? { repo, what, attachments: pictures.map(({ path }) => path) } : { session_id: session };
  const response = await callBridge(mission.id ? `/api/missions/${mission.id}/ships` : `/api/ships/${mission.lead}/ships`, body).catch(() => null);
  shipForm.sending = false;
  if (!response?.ok) {
    shipForm.notice = !response ? "The bridge didn't answer. Try again."
      : response.status === 409 ? await response.text()
      : "The bridge refused that. Reload the page and try again.";
    drawShipForm();
    return;
  }
  findElement("ship-form").close();
  await refreshBridge();
}

function drawShipChoices(parent) {
  const { mission, mode } = shipForm;
  if (mode === "start") {
    makeElement("p", { class: "label", text: "Repo" }, parent);
    drawRepoPicker(shipRepo, "Repo", parent);
    makeElement("label", { for: "ship-what", text: "What it should do" }, parent);
    const what = makeElement("textarea", { id: "ship-what", class: "typed", rows: 4, "data-field": "ship-what" }, parent);
    what.value = shipForm.what;
    what.addEventListener("input", () => { shipForm.what = what.value; });
    const drop = makeElement("div", { class: "picture-drop" }, parent);
    makeElement("p", { class: "hint", text: "Paste or drop screenshots anywhere here, and the session gets their paths." }, drop);
    drawPictures(shipForm.pictures, drop, index => { shipForm.pictures.splice(index, 1); drawShipForm(); });
    return;
  }
  const ships = fleet.ships.filter(ship => !mission.ships.includes(ship.session_id));
  makeElement("p", { id: "ship-sessions", class: "label", text: "Running sessions" }, parent);
  const choices = makeElement("div", { class: "repo-choices", role: "group", "aria-labelledby": "ship-sessions" }, parent);
  for (const ship of ships) {
    const on = fleet.missions.find(({ id }) => id === ship.mission), refusal = describeBringRefusal(ship, on);
    const button = makeButton(on ? `${ship.name}, on ${on.name}` : ship.name, () => { shipForm.session = ship.session_id; drawShipForm(); }, {
      "aria-pressed": String(shipForm.session === ship.session_id), disabled: Boolean(refusal) && "", title: refusal || ship.repo,
    }, choices);
    if (refusal) makeElement("small", { text: refusal }, button);
  }
  makeElement("p", { class: "hint", text: ships.length
    ? "It moves off any other mission. It hears at its next tool call or your next prompt to it, and the leads hear too."
    : "Every running session is on this mission." }, parent);
}

function drawShipForm() {
  const form = findElement("ship-form"), focused = document.activeElement?.id, { mission, mode } = shipForm;
  form.replaceChildren();
  const bar = makeElement("div", { class: "form-bar" }, form);
  makeElement("h2", { id: "ship-form-title", text: `Add a ship to ${mission.name}` }, bar);
  makeButton("×", () => form.close(), { "aria-label": "Close" }, bar);
  const modes = makeElement("div", { class: "repo-choices ship-modes", role: "group", "aria-label": "How to add it" }, form);
  for (const [key, label] of [["start", "Start a session"], ["bring", "Bring a running session"]]) {
    makeButton(label, () => { Object.assign(shipForm, { mode: key, notice: "" }); drawShipForm(); }, { "aria-pressed": String(mode === key) }, modes);
  }
  drawShipChoices(form);
  if (shipForm.notice) makeElement("p", { class: "form-error", role: "alert", text: shipForm.notice }, form);
  const actions = makeElement("div", { class: "actions" }, form);
  makeButton("Cancel", () => form.close(), {}, actions);
  const label = shipForm.sending ? "Sending…" : shipForm.saving ? "Saving screenshots…" : mode === "start" ? "Start" : "Bring";
  makeButton(label, sendShipForm, { class: "primary", disabled: Boolean(shipForm.sending || shipForm.saving) && "" }, actions);
  if (focused) findElement(focused)?.focus();
}

/** The ships you added that haven't joined yet, then Add a ship, at the end of an open mission's chips or a mission of one's. */
function drawShipStarts(mission, chips) {
  for (const start of mission.starting_ships) {
    const chip = makeElement("div", { class: "ship-chip ship-start" }, chips);
    const text = makeElement("span", {}, chip);
    makeElement("b", { text: start.name }, text);
    const status = makeElement("small", {}, text);
    if (start.error) drawStartError(start.error, status);
    else status.textContent = start.cloning.length ? describeClones(start.cloning) : `Starting in ${start.repo}`;
    if (start.kind === "worker") continue;
    if (start.error && start.prompt_saved) makeButton("Try again", () => changeShipStart(start, "retry"), { "aria-label": `Try again to start ${start.name}`, "data-field": `retry start ${start.id}` }, chip);
    makeButton("Dismiss", () => changeShipStart(start, "dismiss"), { "aria-label": `Dismiss ${start.name}`, "data-field": `dismiss start ${start.id}` }, chip);
  }
  makeButton("Add a ship", () => openShipForm(mission), { class: "ship-chip add-ship", "data-field": "add-ship" }, chips);
}

async function changeShipStart(start, change) {
  await callBridge(`/api/ship-starts/${start.id}/${change}`, {}).catch(() => null);
  await refreshBridge();
}

takePictures(findElement("ship-form"), shipForm, drawShipForm);
