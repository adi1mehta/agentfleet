let conversation = null;
let loadingFrom = null;

function openConversation(session) {
  view.talking = session;
  conversation = loadingFrom = null;
  delete drawn.waiting;
  delete clickPauses.waiting;
  findElement("conversation").replaceChildren();
  findElement("waiting").replaceChildren();
  drawBridge();
  refreshConversation();
}

function closeConversation() {
  view.talking = null;
  drawBridge();
}

function drawLine(line) {
  const element = makeElement("div", { class: line.kind, "data-offset": line.offset });
  if (line.at) element.title = new Date(line.at).toLocaleString();
  if (line.kind === "reply" || line.kind === "note") {
    element.classList.add("said");
    element.appendChild(formatText(line.text));
  } else if (line.kind === "steps") {
    element.textContent = `${line.count} ${line.count === 1 ? "step" : "steps"}`;
  } else if (line.kind === "answer") {
    makeElement("b", { text: line.question }, element);
    element.append(line.text);
  } else {
    element.textContent = line.text;
  }
  if (line.pictures) drawSavedPictures(line.pictures, element);
  return element;
}

const savedPictures = new Map();

/** A screenshot you sent, read with the bridge's key as a data URL, since an image can't send the key and the page allows only those. */
function loadSavedPicture(name) {
  if (!savedPictures.has(name)) {
    const loading = callBridge(`/api/attachments/${name}`).then(async response => (response.ok ? readPicture(await response.blob()) : null));
    savedPictures.set(name, loading.catch(() => savedPictures.delete(name) && null));
  }
  return savedPictures.get(name);
}

function drawSavedPictures(pictures, parent) {
  const list = makeElement("div", { class: "pictures" }, parent);
  const makeGoneNote = () => makeElement("span", { class: "picture-gone", text: "Screenshot no longer saved" });
  for (const { name, saved } of pictures) {
    if (!saved) {
      list.appendChild(makeGoneNote());
      continue;
    }
    const button = makeButton("", () => button.setAttribute("aria-pressed", String(button.getAttribute("aria-pressed") !== "true")), {
      class: "shown-picture", "aria-label": "Screenshot", "aria-pressed": "false",
    }, list);
    loadSavedPicture(name).then(url => (url ? makeElement("img", { src: url, alt: "" }, button) : button.replaceWith(makeGoneNote())));
  }
}

const checkAtEnd = scroll => scroll.scrollHeight - scroll.scrollTop - scroll.clientHeight < 60;

function scrollToLatest(scroll) {
  scroll.scrollTop = scroll.scrollHeight;
  const latest = findElement("conversation").lastElementChild;
  // A finished reply taller than the pane opens at its first line.
  if (latest?.matches(".reply") && latest.offsetTop - scroll.offsetTop < scroll.scrollTop) scroll.scrollTop = latest.offsetTop - scroll.offsetTop - 16;
}

function drawWaitingHails() {
  const hails = listShipMessages(view.talking).filter(message => findKind(message) === "hail"), ship = findShip(view.talking);
  // An order that joins or leaves the queue moves the hails above it.
  pauseClicks("waiting", [findElement("ship-links").offsetHeight, listQueuedOrders(view.talking).length, hails.map(({ id, request }) => [id, request?.key, sentAnswers.get(id)])]);
  redrawElement("waiting", [hails, notices, [...sentAnswers], ship.listening], box => hails.forEach(hail => drawMessage(hail, box)));
}

async function refreshConversation() {
  const session = view.talking;
  // Behind settings the conversation has no height, so nothing could tell where it is scrolled to.
  if (!session || view.settings) return;
  const known = conversation;
  const response = await callBridge(`/api/ships/${session}/messages${known ? `?after=${known.resume}` : ""}`);
  if (!response.ok) return;
  const page = await response.json();
  if (session !== view.talking || known !== conversation || view.settings) return;
  const list = findElement("conversation"), scroll = findElement("scroll");
  const atEnd = checkAtEnd(scroll);
  const continues = known && page.start === known.resume;
  const replaced = continues ? known.lines.filter(line => line.offset >= page.start) : [];
  const changed = !continues || JSON.stringify(replaced) !== JSON.stringify(page.messages);
  if (changed) {
    for (const element of [...list.children]) {
      if (!continues || Number(element.dataset.offset) >= page.start) element.remove();
    }
    list.append(...page.messages.map(drawLine));
  }
  conversation = {
    start: continues ? known.start : page.start, resume: page.resume,
    lines: [...(continues ? known.lines.filter(line => line.offset < page.start) : []), ...page.messages],
  };
  if (!continues || (atEnd && changed)) scrollToLatest(scroll);
  else if (atEnd) scroll.scrollTop = scroll.scrollHeight;
  if (!continues) loadEarlierLines();
}

async function loadEarlierLines() {
  const scroll = findElement("scroll");
  const session = view.talking, before = conversation?.start;
  if (!session || !before || view.settings || loadingFrom === before || scroll.scrollTop > 300) return;
  loadingFrom = before;
  const response = await callBridge(`/api/ships/${session}/messages?before=${before}`).catch(() => null);
  const page = response?.ok && await response.json();
  loadingFrom = null;
  if (!page || session !== view.talking || view.settings || conversation?.start !== before) return;
  const height = scroll.scrollHeight;
  findElement("conversation").prepend(...page.messages.map(drawLine));
  scroll.scrollTop += scroll.scrollHeight - height;
  conversation = { ...conversation, start: page.start, lines: [...page.messages, ...conversation.lines] };
  loadEarlierLines();
}
