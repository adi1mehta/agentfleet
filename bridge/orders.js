const DRAFT_KEY = "orderDraft ";
const orderNotices = {};

// Kept in the browser under each ship, so what you typed outlives a reload and is the same in every tab.
const readDraft = session => localStorage.getItem(DRAFT_KEY + session) || "";

function saveDraft(session, text) {
  if (text.trim()) localStorage.setItem(DRAFT_KEY + session, text);
  else localStorage.removeItem(DRAFT_KEY + session);
}

/** Puts an order's text back in its ship's box, below what you typed there since, so it never moves your cursor. */
function returnOrder({ session_id: session, text }) {
  const draft = readDraft(session);
  // Another tab may have put it back already.
  if (!`\n\n${draft}\n\n`.includes(`\n\n${text}\n\n`)) saveDraft(session, [draft, text].filter(Boolean).join("\n\n"));
  delete drawn["order-box"];
}

/** Puts the orders of the last start of the bridge back in their boxes, since it keeps them only in memory. */
function returnLostOrders(nextFleet) {
  if (fleet.start_id === nextFleet.start_id) return;
  for (const order of fleet.orders) {
    returnOrder(order);
    orderNotices[order.session_id] = `The bridge restarted, so your queued orders are back in the box. ${order.ship} may have taken one: its conversation shows it.`;
  }
}

async function sendOrder({ session_id: session, name }) {
  const text = readDraft(session);
  if (!text) return;
  saveDraft(session, "");
  delete drawn["order-box"];
  orderNotices[session] = "";
  drawBridge();
  const response = await callBridge(`/api/ships/${session}/orders`, { text }).catch(() => null);
  if (!response?.ok) {
    returnOrder({ session_id: session, text });
    orderNotices[session] = response ? `${name} can't take orders right now, so yours is back in the box.` : "Your order didn't reach the bridge. Send it again.";
    drawBridge();
  }
  await refreshBridge();
}

/** Takes an order off the bridge and puts it back in its ship's box. A ship that left has no box, so its order is dropped. */
async function takeBackOrder(order, button) {
  const { session_id: session } = order;
  button.disabled = true;
  const response = await callBridge(`/api/ships/${session}/orders/cancel`, { id: order.id }).catch(() => null);
  button.disabled = Boolean(response);
  orderNotices[session] = response?.status === 409 ? "That order had already left the queue." : "";
  const ship = findShip(session);
  if (response?.ok && ship) {
    returnOrder(order);
    if ((view.talking || view.open?.session_id || view.session) !== session) zoomTo(ship.repo, session);
  }
  await refreshBridge();
}

const listQueuedOrders = session => fleet.orders.filter(order => order.session_id === session && !order.returned);

function drawQueuedOrders(ship, list) {
  for (const order of listQueuedOrders(ship.session_id)) {
    const row = makeElement("div", { class: "queued-order" }, list);
    makeElement("b", { text: ship.in_turn ? "Queued" : "Sending" }, row);
    makeElement("span", { text: order.text }, row);
    makeButton("×", ({ currentTarget }) => takeBackOrder(order, currentTarget), { "aria-label": `Take back: ${order.text}`, title: "Put it back in the box", "data-field": `take back ${order.id}` }, row);
  }
}

/** The orders that won't run by themselves: their session ended, or an API error ended the turn they waited for. */
function drawReturnedOrders() {
  const returned = fleet.orders.filter(order => order.returned);
  findElement("returned-orders").hidden = !returned.length;
  redrawElement("returned-orders", returned.map(order => [order, Boolean(findShip(order.session_id))]), list => {
    for (const order of returned) {
      const row = makeElement("div", { class: "returned-order" }, list), action = findShip(order.session_id) ? "Take back" : "Dismiss";
      makeElement("b", { text: `Not taken by ${order.ship}` }, row);
      makeElement("span", { text: order.text }, row);
      makeButton(action, ({ currentTarget }) => takeBackOrder(order, currentTarget), { "aria-label": `${action}: ${order.text}`, "data-field": `returned ${order.id}` }, row);
    }
  });
}

function drawOrderBox(ship, box) {
  const { session_id: session, name } = ship;
  if (orderNotices[session]) makeElement("p", { class: "hint", role: "status", text: orderNotices[session] }, box);
  if (!ship.listening) {
    makeElement("p", { class: "hint", text: `Reply in the terminal. ${name} takes orders from here after your next prompt there.` }, box);
    return;
  }
  const typed = makeElement("textarea", { class: "typed", rows: 1, "aria-label": `Orders for ${name}`, "data-field": `orders ${session}` }, box);
  const send = makeButton("Send", () => sendOrder(ship), { "data-field": `send orders ${session}` }, box);
  const updateSend = () => { send.disabled = !typed.value.trim(); };
  typed.value = readDraft(session);
  updateSend();
  typed.addEventListener("input", () => {
    saveDraft(session, typed.value);
    updateSend();
  });
  typed.addEventListener("keydown", event => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      sendOrder(ship);
    }
  });
}

/** The box for the ship in the reader. A picker or a permission prompt has its own buttons, so its card goes without. */
function drawOrders(ship) {
  const { open, talking } = view;
  const answering = !talking && open && checkWaiting(open) && (open.kind === "picker" || open.kind === "permission");
  const shown = Boolean(fleet.paired && ship && !answering);
  findElement("orders").hidden = !shown;
  if (!shown) return;
  const { session_id: session, name, listening } = ship, queued = listQueuedOrders(session);
  pauseClicks("queued-orders", queued.map(({ id }) => id));
  redrawElement("queued-orders", [session, queued, ship.in_turn], list => drawQueuedOrders(ship, list));
  redrawElement("order-box", [session, name, listening, orderNotices[session]], box => drawOrderBox(ship, box));
  const typed = findElement("order-box").querySelector("textarea");
  if (typed) typed.placeholder = ship.in_turn ? `Orders for ${name}, once its turn ends` : `Orders for ${name}`;
}

window.addEventListener("storage", ({ key }) => {
  if (!key?.startsWith(DRAFT_KEY)) return;
  delete drawn["order-box"];
  drawBridge();
});
