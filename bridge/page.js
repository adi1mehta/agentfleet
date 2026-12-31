const TEXT_TAGS = [
  "p", "br", "hr", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "li", "strong", "em", "del", "code", "pre", "blockquote", "a",
  "table", "thead", "tbody", "tr", "th", "td",
];
const CLICK_PAUSE_MS = 700;
const drawn = {};
const clickPauses = {};

const shownTexts = new Set();
const findElement = id => document.getElementById(id);

function makeElement(tag, { text, style = {}, ...attrs } = {}, parent) {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  for (const [name, value] of Object.entries(style)) element.style.setProperty(name, value);
  for (const [name, value] of Object.entries(attrs)) if (value !== undefined && value !== false) element.setAttribute(name, value);
  parent?.appendChild(element);
  return element;
}

function makeButton(text, onClick, attrs, parent) {
  const button = makeElement("button", { type: "button", text, ...attrs }, parent);
  button.addEventListener("click", onClick);
  return button;
}

/** Draws a part of the page again only when its content changed, keeping the focus and scroll position. */
function redrawElement(id, content, draw) {
  const shown = JSON.stringify(content);
  if (drawn[id] === shown) return;
  drawn[id] = shown;
  const container = findElement(id), { scrollTop, scrollLeft } = container;
  const focused = container.contains(document.activeElement) ? document.activeElement : null;
  const field = focused?.dataset.field, caret = focused?.value ? focused.selectionStart : null;
  container.replaceChildren();
  draw(container);
  Object.assign(container, { scrollTop, scrollLeft });
  const target = field ? container.querySelector(`[data-field="${CSS.escape(field)}"]`) : null;
  (target || focused && container)?.focus({ preventScroll: true });
  if (typeof caret === "number") target?.setSelectionRange?.(caret, caret);
}

/** Lets no click through for a moment after other buttons take a place, so a click meant for the last ones can't allow a command. */
function pauseClicks(id, buttons, moved) {
  const shown = JSON.stringify(buttons), container = findElement(id);
  if (clickPauses[id]?.shown === shown && !moved) return;
  clearTimeout(clickPauses[id]?.timer);
  container.toggleAttribute("data-paused", true);
  clickPauses[id] = { shown, timer: setTimeout(() => container.removeAttribute("data-paused"), CLICK_PAUSE_MS) };
}

/** Folds each text taller than its share of the screen behind Show more, until you open it. */
function foldLongText(container) {
  for (const text of container.querySelectorAll("[data-fold]")) {
    if (shownTexts.has(text.dataset.fold)) continue;
    text.toggleAttribute("data-folded", true);
    if (text.scrollHeight <= text.clientHeight + 1) {
      text.removeAttribute("data-folded");
      continue;
    }
    text.after(makeButton("Show more", () => {
      shownTexts.add(text.dataset.fold);
      drawBridge();
    }, { class: "show-more", "data-field": `show more ${text.dataset.fold}` }));
  }
}

function describeAge(seconds) {
  const minutes = Math.floor((Date.now() / 1000 - seconds) / 60);
  if (minutes < 1) return "now";
  if (minutes < 60) return `${minutes} min`;
  return minutes < 1440 ? `${Math.floor(minutes / 60)} h` : `${Math.floor(minutes / 1440)} d`;
}

function describePastAge(seconds) {
  const age = describeAge(seconds);
  return age === "now" ? "just now" : `${age} ago`;
}

/** An age that stays current by itself, so time passing doesn't draw the part around it again. */
function makeAge(seconds, parent, attrs) {
  return makeElement("time", { "data-at": seconds, ...attrs }, parent);
}

function updateAges() {
  for (const element of document.querySelectorAll("time[data-at]")) {
    const age = ("past" in element.dataset ? describePastAge : describeAge)(element.dataset.at);
    if (element.textContent !== age) element.textContent = age;
  }
}

// With no tokenizer for HTML, marked shows it as text.
marked.use({ breaks: true, tokenizer: { html() {}, tag() {} }, renderer: { checkbox: ({ checked }) => checked ? "☑ " : "☐ " } });

function formatText(text) {
  let html;
  try {
    html = marked.parse(text);
  } catch {
    return document.createTextNode(text);
  }
  const fragment = DOMPurify.sanitize(html, {
    ALLOWED_TAGS: TEXT_TAGS, ALLOWED_ATTR: ["href", "start"], ADD_URI_SAFE_ATTR: ["start"], ALLOWED_URI_REGEXP: /^https?:\/\//i,
    RETURN_DOM_FRAGMENT: true,
  });
  for (const link of fragment.querySelectorAll("a[href]")) {
    Object.assign(link, { target: "_blank", rel: "noopener noreferrer", title: link.href });
  }
  return fragment;
}

async function callBridge(path, body) {
  const headers = { "X-Bridge-Key": localStorage.getItem("bridgeKey") || "", "Content-Type": "application/json" };
  try {
    const response = await fetch(path, body === undefined ? { headers } : { method: "POST", headers, body: JSON.stringify(body) });
    findElement("trouble").textContent = "";
    return response;
  } catch (error) {
    findElement("trouble").textContent = "The bridge isn't answering. Start it again with agentfleet bridge start.";
    throw error;
  }
}

// Screenshots

const PICTURE_TYPES = ["image/png", "image/jpeg", "image/gif", "image/webp"];
const listEventPictures = event => [...((event.clipboardData || event.dataTransfer)?.files || [])].filter(file => PICTURE_TYPES.includes(file.type));
const describePictures = pictures => (pictures.length ? `Screenshots: ${pictures.map(({ path }) => path).join(", ")}` : "");

const readPicture = file => new Promise((resolve, reject) => {
  const reader = new FileReader();
  reader.onload = () => resolve(reader.result);
  reader.onerror = reject;
  reader.readAsDataURL(file);
});

const REFUSED_PICTURE = "The bridge didn't save a screenshot: it takes PNG, JPEG, GIF and WebP pictures up to 11 MB.";

/** Saves pictures on the bridge, where only you can read them, with each one's path and a preview, and counts the ones it refused. */
async function savePictures(files) {
  const saved = [];
  for (const file of files) {
    try {
      const url = await readPicture(file);
      const response = await callBridge("/api/attachments", { type: file.type, data: url.split(",")[1] });
      if (response.ok) saved.push({ path: (await response.json()).path, url, name: file.name || "screenshot" });
    } catch {
      // An unreadable file or no answer from the bridge counts as refused.
    }
  }
  return { saved, refused: files.length - saved.length };
}

const makeTyping = () => ({ pictures: [], saving: 0, notice: "" });

/** Lets you paste or drop screenshots on an element: each is saved and added to `typing.pictures`, and a refused one sets `typing.notice`. */
function takePictures(element, typing, redraw) {
  element.addEventListener("dragover", event => event.preventDefault());
  for (const kind of ["paste", "drop"]) {
    element.addEventListener(kind, async event => {
      const files = listEventPictures(event);
      if (!files.length) return;
      event.preventDefault();
      typing.saving += 1;
      redraw();
      const { saved, refused } = await savePictures(files);
      typing.saving -= 1;
      typing.pictures.push(...saved);
      if (refused) typing.notice = REFUSED_PICTURE;
      redraw();
    });
  }
}

function drawPictures(pictures, parent, remove) {
  const list = makeElement("div", { class: "pictures" }, parent);
  pictures.forEach((picture, index) => {
    const item = makeElement("span", { class: "picture" }, list);
    makeElement("img", { src: picture.url, alt: picture.name }, item);
    makeButton("×", () => remove(index), { "aria-label": `Remove ${picture.name}`, "data-field": `remove picture ${index}` }, item);
  });
}

const bridgeTabs = new BroadcastChannel("bridge-tabs");
bridgeTabs.addEventListener("message", event => event.data === "anyone here?" && bridgeTabs.postMessage("here"));

function closeDuplicateTab() {
  // The tab a restart opens has paired every bridge tab in this browser, which read the key from storage.
  const close = event => event.data === "here" && window.close();
  bridgeTabs.addEventListener("message", close);
  setTimeout(() => bridgeTabs.removeEventListener("message", close), 2000);
  bridgeTabs.postMessage("anyone here?");
}

async function pairBrowser() {
  const code = new URLSearchParams(location.hash.slice(1)).get("pair");
  if (!code) return;
  history.replaceState(null, "", location.pathname);
  const response = await callBridge("/api/pair", { code });
  if (!response.ok) return;
  localStorage.setItem("bridgeKey", (await response.json()).key);
  closeDuplicateTab();
}
