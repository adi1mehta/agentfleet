const SHIP_LOOKS = 12;

function chooseShipLook(session) {
  return [...session].reduce((sum, letter) => (sum * 31 + letter.codePointAt(0)) % 9973, 7) % SHIP_LOOKS;
}

function drawShip(ship, parent, style = {}) {
  return makeElement("span", {
    class: "ship", "aria-hidden": "true", "data-flying": ship.state === "underway" && "", style: { "--look": chooseShipLook(ship.session_id), ...style },
  }, parent);
}

function drawMarks(counts, parent) {
  const marks = makeElement("span", { class: "marks" }, parent);
  for (const [kind, count] of counts) {
    const mark = makeElement("span", { class: "mark", title: describeCounts([[kind, count]]) }, marks);
    makeElement("span", { class: `icon ${kind}`, "aria-hidden": "true" }, mark);
    mark.append(count);
  }
}

function checkShipWaiting(ship) {
  return listShipMessages(ship.session_id).some(message => message.kind !== "report");
}

function describeShipLook(ship) {
  return { "data-working": ship.state === "underway" && "", "data-waiting": checkShipWaiting(ship) && "" };
}

function drawStripGroup(entry, strip) {
  const quiet = entry.key === ENDED_KEY || (!entry.messages.length && !entry.mission?.starting && !entry.ships.some(session => findShip(session)?.state === "underway"));
  const group = makeElement("div", { class: "fleet-group", "data-open": entry.key === findShownMission()?.key && "", "data-quiet": quiet && "" }, strip);
  makeButton(entry.name, () => pickMission(entry.key), { class: "fleet-name", title: entry.name, "aria-label": `Show the mission ${entry.name}`, "data-field": `strip ${entry.key}` }, group);
  const line = makeElement("span", { class: "fleet-line" }, group), ships = makeElement("span", { class: "fleet-ships" }, line);
  if (entry.mission?.starting) makeElement("span", { class: "hint", text: entry.mission.error ? "Didn't start" : entry.mission.cloning.length ? "Cloning" : "Starting" }, ships);
  if (entry.ships.some(session => findShip(session)?.runtime === "codex")) makeElement("span", { class: "hint", text: "Codex" }, ships);
  if (entry.key === ENDED_KEY) makeElement("span", { class: "hint", text: describeMissionCount(entry.ended.length) }, ships);
  for (const ship of entry.ships.map(findShip).filter(Boolean)) {
    const label = `${nameShip(ship.name, ship.session_id)}, ${STATES[ship.state].toLowerCase()}${checkShipWaiting(ship) ? ", waiting on you" : ""}`;
    const button = makeButton(undefined, () => openShip(entry.key, ship.session_id), {
      class: "fleet-ship", ...describeShipLook(ship), title: label, "aria-label": label, "data-field": `ship ${ship.session_id}`,
    }, ships);
    drawShip(ship, button);
  }
  drawMarks(countKinds(entry.messages), line);
}

/** Every mission with what waits on you in it, the steps no running ship waits on first; search narrows it. */
function drawStrip() {
  const missions = listMissions().filter(matchMission), open = findShownMission()?.key;
  const shown = [view.words, missions.map(entry => [entry.key, entry.name, entry.mission?.starting, entry.mission?.error, entry.mission?.cloning?.length, entry.key === open, countKinds(entry.messages), entry.ended?.length,
    entry.ships.map(session => [session, findShip(session)?.name, findShip(session)?.state, findShip(session) && checkShipWaiting(findShip(session))])])];
  findElement("strip").toggleAttribute("data-flying", fleet.ships.some(ship => ship.state === "underway"));
  redrawElement("strip", shown, strip => {
    if (!missions.length && view.words) makeElement("p", { class: "empty", text: `No mission has "${view.words}".` }, strip);
    missions.forEach(entry => drawStripGroup(entry, strip));
  });
}
