const DRAFT_KEY = "orderDraft ";
const orderBoxes = {};
const findOrderBox = session => (orderBoxes[session] ||= makeTyping());

// Kept in the browser under each ship, so what you typed outlives a reload and is the same in every tab.
const readDraft = session => localStorage.getItem(DRAFT_KEY + session) || "";

function saveDraft(session, text) {
  if (text.trim()) localStorage.setItem(DRAFT_KEY + session, text);
  else localStorage.removeItem(DRAFT_KEY + session);
}

/** Puts an order's text back in its ship's box, below what you typed there since, so it never moves your cursor. */
function returnOrder(session, text) {
  saveDraft(session, [readDraft(session), text].filter(Boolean).join("\n\n"));
  delete drawn["order-box"];
}

/** Puts the orders of the last start of the bridge back in their boxes, since it keeps them only in memory. */
function returnLostOrders(nextFleet) {
  if (fleet.start_id === nextFleet.start_id) return;
  const typed = fleet.orders.filter(order => !order.step_id && !order.notice);
  for (const session of new Set(typed.map(order => order.session_id))) {
    const orders = typed.filter(order => order.session_id === session), text = orders.map(order => order.text).join("\n\n");
    // Another tab may have put them back already.
    if (!`\n\n${readDraft(session)}\n\n`.includes(`\n\n${text}\n\n`)) returnOrder(session, text);
    findOrderBox(session).notice = `The bridge restarted, so your queued orders are back in the box. ${orders[0].ship} may have taken one: its conversation shows it.`;
  }
}

async function sendOrder(ship) {
  const { session_id: session, name } = ship;
  const box = findOrderBox(session);
  if (box.saving || box.starting) return;
  const text = [readDraft(session), describePictures(box.pictures)].filter(Boolean).join("\n\n");
  const subject = !view.talking && view.open ? { entry_id: view.open.id } : {};
  if (!text) return;
  if (ship.parked) return startWithOrder(ship, text, subject);
  saveDraft(session, "");
  Object.assign(box, makeTyping());
  delete drawn["order-box"];
  drawBridge();
  const response = await callBridge(`/api/ships/${session}/orders`, { text, ...subject }).catch(() => null);
  if (!response?.ok) {
    returnOrder(session, text);
    box.notice = response ? `${name} can't take orders right now, so yours is back in the box.` : "Your order didn't reach the bridge. Send it again.";
    drawBridge();
  }
  await refreshBridge();
}

/** Takes an order off the bridge and puts it back in its ship's box, or a check's step back in the list. When the ship left, the check is dropped and its step stays done. A notice is only dropped. */
async function takeBackOrder(order, button) {
  const { session_id: session } = order;
  button.disabled = true;
  if (order.step_id && !order.notice && findShip(session)) {
    await restoreMessages({ ids: [order.step_id] });
    button.disabled = false;
    return;
  }
  const response = await callBridge(`/api/ships/${session}/orders/cancel`, { id: order.id }).catch(() => null);
  button.disabled = Boolean(response);
  findOrderBox(session).notice = response?.status === 409 ? "That order had already left the queue." : "";
  const ship = findShip(session);
  if (response?.ok) fleet.orders = fleet.orders.filter(({ id }) => id !== order.id);
  if (response?.ok && ship && !order.notice) {
    returnOrder(session, order.text);
    if (findOrdersSession() !== session) openShip(findShipKey(session), session);
  }
  drawBridge();
  await refreshBridge();
}

/** Starts a stopped ship with the order, which stays in its box until the ship has it, since a start takes seconds and can fail. */
async function startWithOrder({ session_id: session, name }, text, subject) {
  const box = findOrderBox(session);
  Object.assign(box, { starting: true, notice: `Starting ${name} with your order.` });
  drawBridge();
  const response = await callBridge(`/api/ships/${session}/orders`, { text, ...subject }).catch(() => null);
  const reason = response && !response.ok ? await response.text() : "";
  box.starting = false;
  box.notice = !response ? `The bridge stopped answering. The conversation of ${name} shows whether it got your order.` : response.ok ? "" : `${name} didn't start, so your order is still here: ${reason}`;
  if (response?.ok) {
    saveDraft(session, "");
    box.pictures = [];
  }
  delete drawn["order-box"];
  await refreshBridge();
  drawBridge();
}

const listQueuedOrders = session => fleet.orders.filter(order => order.session_id === session && !order.returned);

function drawQueuedOrders(ship, list) {
  for (const order of listQueuedOrders(ship.session_id)) {
    const row = makeElement("div", { class: "queued-order" }, list);
    makeElement("b", { text: order.notice ? "From the bridge" : ship.in_turn ? "Queued" : ship.parked ? "Waiting" : "Sending" }, row);
    makeElement("span", { text: order.text }, row);
    const label = order.notice ? "Don't send" : "Take back", title = order.notice ? "Don't tell the ship" : order.step_id ? "Put the step back in the list" : "Put it back in the box";
    makeButton("×", ({ currentTarget }) => takeBackOrder(order, currentTarget), { "aria-label": `${label}: ${order.text}`, title, "data-field": `take back ${order.id}` }, row);
  }
}

/** The orders that won't run by themselves: their session ended, or an API error ended the turn they waited for. */
function drawReturnedOrders() {
  const returned = fleet.orders.filter(order => order.returned);
  pauseClicks("returned-orders", returned.map(({ id }) => id));
  redrawElement("returned-orders", returned.map(order => [order, Boolean(findShip(order.session_id))]), list => {
    for (const order of returned) {
      const row = makeElement("div", { class: "returned-order" }, list), action = findShip(order.session_id) && !order.notice ? "Take back" : "Dismiss";
      makeElement("b", { text: `Not taken by ${order.ship}` }, row);
      makeElement("span", { text: order.text }, row);
      makeButton(action, ({ currentTarget }) => takeBackOrder(order, currentTarget), { "aria-label": `${action}: ${order.text}`, "data-field": `returned ${order.id}` }, row);
    }
  });
}

function drawOrderBox(ship, box, leading) {
  const { session_id: session, name, parked, start_error: error } = ship, { pictures, saving, starting, notice } = findOrderBox(session);
  if (leading) makeElement("p", { class: "hint", text: `To ${name}, who leads the mission.` }, box);
  if (notice) makeElement("p", { class: "hint", role: "status", text: notice }, box);
  if (parked && !notice) {
    const failed = error ? ` The last start failed: ${error}` : "";
    makeElement("p", { class: "hint", text: `Claude Code stopped ${name} while it waited. Your order starts it again, which takes a few seconds longer.${failed}` }, box);
  }
  if (!ship.listening) {
    if (readDraft(session)) makeElement("p", { class: "kept-draft", text: readDraft(session) }, box);
    if (ship.runtime === "codex") return void makeElement("p", { class: "hint", text: "Reply in the terminal. Codex takes no orders from the bridge." }, box);
    makeElement("p", { class: "hint", text: `Reply in the terminal. ${name} takes orders from here after your next prompt there.` }, box);
    return;
  }
  const typed = makeElement("textarea", { class: "typed", rows: 1, "aria-label": `Orders for ${name}`, "data-field": `orders ${session}`, ...(starting ? { readonly: "" } : {}) }, box);
  const send = makeButton("Send", () => sendOrder(ship), { "data-field": `send orders ${session}` }, box);
  const updateSend = () => { send.disabled = Boolean(saving || starting) || (!typed.value.trim() && !pictures.length); };
  typed.value = readDraft(session);
  updateSend();
  typed.addEventListener("input", () => {
    saveDraft(session, typed.value);
    updateSend();
  });
  takePictures(typed, findOrderBox(session), drawBridge);
  if (pictures.length) drawPictures(pictures, box, index => {
    pictures.splice(index, 1);
    drawBridge();
  });
  typed.addEventListener("keydown", event => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      sendOrder(ship);
    }
  });
}

/** The box for the ship in the reader. A picker or a permission prompt has its own buttons, so its card goes without. */
function drawOrders(ship, leading) {
  const { open, talking } = view;
  const answering = !talking && open && checkWaiting(open) && (open.kind === "picker" || open.kind === "permission");
  const shown = Boolean(fleet.paired && ship && !answering);
  findElement("orders").hidden = !shown;
  if (!shown) return;
  const { session_id: session, name, listening, parked, start_error: error } = ship, queued = listQueuedOrders(session);
  pauseClicks("queued-orders", queued.map(({ id }) => id));
  redrawElement("queued-orders", [session, queued, ship.in_turn, parked], list => drawQueuedOrders(ship, list));
  const { pictures, saving, starting, notice } = findOrderBox(session);
  redrawElement("order-box", [session, name, listening, parked, error, starting, notice, leading, pictures.map(({ path }) => path), saving], box => drawOrderBox(ship, box, leading));
  const typed = findElement("order-box").querySelector("textarea");
  if (typed) typed.placeholder = `${ship.in_turn ? `Orders for ${name}, at its next tool call` : `Orders for ${name}`}. Paste a screenshot to attach it.`;
}

window.addEventListener("storage", ({ key }) => {
  if (!key?.startsWith(DRAFT_KEY)) return;
  delete drawn["order-box"];
  drawBridge();
});
