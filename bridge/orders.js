// Kept in the browser, so what you typed outlives a reload and a restart of the bridge.
const orderDrafts = JSON.parse(localStorage.getItem("orderDrafts") || "{}");
const orderNotices = {};

function saveDraft(session, text) {
  if (text.trim()) orderDrafts[session] = text;
  else delete orderDrafts[session];
  localStorage.setItem("orderDrafts", JSON.stringify(orderDrafts));
}

function returnOrder(session, text) {
  saveDraft(session, [text, orderDrafts[session]].filter(Boolean).join("\n\n"));
  delete drawn["order-box"];
}

/** Puts every queued order back in its box: the bridge holds them in memory, so they end with it. */
function returnQueuedOrders() {
  for (const ship of fleet.ships) {
    for (const order of [...ship.queued_orders].reverse()) returnOrder(ship.session_id, order.text);
  }
}

async function sendOrder({ session_id: session, name }) {
  const text = orderDrafts[session];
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

async function takeBackOrder({ session_id: session, name }, order) {
  const response = await callBridge(`/api/ships/${session}/orders/cancel`, { id: order.id }).catch(() => null);
  if (response?.ok) returnOrder(session, order.text);
  orderNotices[session] = response?.status === 409 ? `${name} already took that order.` : "";
  await refreshBridge();
}

const checkInTurn = ship => ship.state === "underway" || listShipMessages(ship.session_id).some(({ kind }) => kind === "picker" || kind === "permission");

function drawQueuedOrders(ship, list) {
  for (const order of ship.queued_orders) {
    const row = makeElement("div", { class: "queued-order" }, list);
    makeElement("b", { text: checkInTurn(ship) ? "Queued" : "Sending" }, row);
    makeElement("span", { text: order.text }, row);
    makeButton("×", () => takeBackOrder(ship, order), { "aria-label": `Take back: ${order.text}`, title: "Put it back in the box", "data-field": `take back ${order.id}` }, row);
  }
}

function drawOrderBox(ship, box) {
  const { session_id: session, name } = ship;
  if (orderNotices[session]) makeElement("p", { class: "hint", role: "status", text: orderNotices[session] }, box);
  if (!ship.listening) {
    makeElement("p", { class: "hint", text: `Reply in the terminal. ${name} takes orders from here once it finishes a turn there.` }, box);
    return;
  }
  const typed = makeElement("textarea", { class: "typed", rows: 1, "aria-label": `Orders for ${name}`, "data-field": `orders ${session}` }, box);
  const send = makeButton("Send", () => sendOrder(ship), { "data-field": `send orders ${session}` }, box);
  const updateSend = () => { send.disabled = !typed.value.trim(); };
  typed.value = orderDrafts[session] || "";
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
  redrawElement("queued-orders", [session, queued, checkInTurn(ship)], list => drawQueuedOrders(ship, list));
  redrawElement("order-box", [session, name, listening, orderNotices[session]], box => drawOrderBox(ship, box));
  const typed = findElement("order-box").querySelector("textarea");
  if (typed) typed.placeholder = checkInTurn(ship) ? `Orders for ${name}, once its turn ends` : `Orders for ${name}`;
}
