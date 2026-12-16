const DRAFT_KEY = "orderDraft ";
const orderNotices = {};

// Kept in the browser under each ship, so what you typed outlives a reload and is the same in every tab.
const readDraft = session => localStorage.getItem(DRAFT_KEY + session) || "";

function saveDraft(session, text) {
  if (text.trim()) localStorage.setItem(DRAFT_KEY + session, text);
  else localStorage.removeItem(DRAFT_KEY + session);
}

function returnOrder(session, text) {
  const draft = readDraft(session);
  // Another tab may have put it back already.
  if (draft !== text && !draft.startsWith(`${text}\n\n`)) saveDraft(session, [text, draft].filter(Boolean).join("\n\n"));
  delete drawn["order-box"];
}

/** Puts queued orders back in the box when the bridge restarted or their ship left, since the bridge drops them then. */
function returnLostOrders(nextFleet) {
  const restarted = fleet.start_id !== nextFleet.start_id;
  for (const { session_id: session, name, queued_orders: queued = [] } of fleet.ships) {
    if (!queued.length || !restarted && nextFleet.ships.some(ship => ship.session_id === session)) continue;
    const text = queued.map(order => order.text).join("\n\n");
    returnOrder(session, text);
    if (restarted) orderNotices[session] = `The bridge restarted, so your queued orders are back in the box. ${name} may have taken one: its conversation shows it.`;
    else lastClear = { text: `${name} left before it took your order: ${text}` };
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
    returnOrder(session, text);
    orderNotices[session] = response ? `${name} can't take orders right now, so yours is back in the box.` : "Your order didn't reach the bridge. Send it again.";
  }
  await refreshBridge();
}

async function takeBackOrder(session, order, button) {
  button.disabled = true;
  const response = await callBridge(`/api/ships/${session}/orders/cancel`, { id: order.id }).catch(() => null);
  if (response?.ok) returnOrder(session, order.text);
  button.disabled = Boolean(response);
  orderNotices[session] = response?.status === 409 ? "That order had already left the queue." : "";
  await refreshBridge();
}

function drawQueuedOrders(ship, list) {
  for (const order of ship.queued_orders) {
    const row = makeElement("div", { class: "queued-order" }, list);
    makeElement("b", { text: ship.in_turn ? "Queued" : "Sending" }, row);
    makeElement("span", { text: order.text }, row);
    makeButton("×", ({ currentTarget }) => takeBackOrder(ship.session_id, order, currentTarget), { "aria-label": `Take back: ${order.text}`, title: "Put it back in the box", "data-field": `take back ${order.id}` }, row);
  }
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
  const { session_id: session, name, listening, queued_orders: queued } = ship;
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
