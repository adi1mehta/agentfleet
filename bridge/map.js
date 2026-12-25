const PLANET_LOOKS = 8;
const SHIP_LOOKS = 12;
const SHIP_SPOTS = [[82, 30], [18, 34], [80, 80], [18, 81], [50, 18], [50, 82]];
let zoomMove = null;

function chooseShipLook(session) {
  return [...session].reduce((sum, letter) => (sum * 31 + letter.codePointAt(0)) % 9973, 7) % SHIP_LOOKS;
}

function drawShip(ship, parent, style = {}) {
  return makeElement("span", {
    class: "ship", "aria-hidden": "true", "data-flying": ship.state === "underway" && "", style: { "--look": chooseShipLook(ship.session_id), ...style },
  }, parent);
}

function drawPlanet(planet, parent) {
  return makeElement("span", { class: "planet", "aria-hidden": "true", style: { "--look": planet.look % PLANET_LOOKS } }, parent);
}

function placePlanet(index, count) {
  return count === 1 ? [50, 52] : [10 + index / (count - 1) * 80, index % 2 ? 33 : 75];
}

function placeShip(index, count) {
  return count <= SHIP_SPOTS.length ? SHIP_SPOTS[index] : [8 + index / (count - 1) * 84, index % 2 ? 27 : 77];
}

function drawMarks(counts, parent) {
  const marks = makeElement("span", { class: "marks" }, parent);
  for (const [kind, count] of counts) {
    const mark = makeElement("span", { class: "mark" }, marks);
    makeElement("span", { class: `icon ${kind}` }, mark);
    mark.append(count);
  }
}

function drawPlace([left, top], { id, name }, counts, onClick, parent) {
  const words = counts.length ? describeCounts(counts) : "nothing waiting";
  const place = makeButton(undefined, onClick, {
    class: "place", "aria-label": `Show only ${name}: ${words}`, "data-field": `place ${id}`, style: { left: `${left}%`, top: `${top}%` },
  }, parent);
  const picture = makeElement("span", {}, place);
  makeElement("span", { class: "place-name", text: name }, place);
  drawMarks(counts, place);
  return picture;
}

function drawAllPlanets(scene) {
  scene.classList.add("scene-planets");
  scene.style.setProperty("min-width", `${fleet.planets.length * 100}px`);
  fleet.planets.forEach((planet, index) => {
    const counts = countKinds(fleet.messages.filter(message => findRepo(message) === planet.name));
    const picture = drawPlace(placePlanet(index, fleet.planets.length), { id: planet.name, name: planet.name }, counts, () => zoomTo(planet.name), scene);
    picture.className = "orbit";
    drawPlanet(planet, picture);
    fleet.ships.filter(ship => ship.repo === planet.name).slice(0, 5).forEach((ship, position) => {
      const angle = -0.6 + position * 2.4;
      drawShip(ship, picture, { left: `calc(50% + ${Math.round(Math.cos(angle) * 72 - 19)}px)`, top: `calc(50% + ${Math.round(Math.sin(angle) * 40 - 9)}px)` });
    });
  });
  const machine = fleet.messages.filter(message => findRepo(message) === MACHINE_PLACE);
  if (!machine.length) return;
  const picture = drawPlace([0, 0], { id: "starbase", name: "This machine" }, countKinds(machine), () => zoomTo(MACHINE_PLACE), scene);
  // The top left corner, below the tabs, stays clear of the planets, however many there are.
  Object.assign(picture.parentElement.style, { left: "60px", top: "104px" });
  makeElement("span", { class: "starbase", "aria-hidden": "true" }, picture);
}

function drawPlanetShips(scene, planet) {
  const ships = fleet.ships.filter(ship => ship.repo === planet.name);
  scene.classList.add("scene-ships");
  scene.style.setProperty("min-width", `${Math.max(640, ships.length > SHIP_SPOTS.length ? ships.length * 110 : 0)}px`);
  drawPlanet(planet, scene);
  makeElement("span", { class: "ring" }, scene);
  ships.forEach((ship, index) => {
    const counts = countKinds(listShipMessages(ship.session_id));
    const picture = drawPlace(placeShip(index, ships.length), { id: ship.session_id, name: ship.name }, counts, () => zoomTo(planet.name, ship.session_id), scene);
    picture.className = "bob";
    drawShip(ship, picture);
  });
}

function drawShipCloseUp(scene, planet, ship) {
  scene.classList.add("scene-ship");
  drawPlanet(planet, scene);
  drawShip(ship, makeElement("span", { class: "bob" }, scene));
  const details = makeElement("div", {}, scene);
  makeElement("h2", { text: ship.name }, details);
  const mission = findMission(ship.mission);
  const text = mission ? `${STATES[ship.state]}, on the mission ` : ship.state === "underway" && ship.orders ? `Under way: ${ship.orders}` : STATES[ship.state];
  const line = makeElement("p", { text }, details);
  if (mission) makeButton(mission.name, () => zoomTo(null, null, mission.id), { "aria-label": `Show only the mission ${mission.name}`, "data-field": "mission" }, line);
  const marks = makeElement("div", { class: "marks" }, details);
  for (const [kind, count] of countKinds(listShipMessages(ship.session_id))) {
    const mark = makeButton(undefined, () => pickTab(kind), { class: "mark", "data-field": `mark ${kind}` }, marks);
    makeElement("span", { class: `icon ${kind}` }, mark);
    mark.append(describeCounts([[kind, count]]));
  }
}

function drawTrail(nav) {
  const ship = findShip(view.session);
  const place = view.planet === MACHINE_PLACE ? "This machine" : view.planet;
  const mission = findMission(view.mission);
  const steps = [["All planets"], view.planet && [place, view.planet], ship && [ship.name, view.planet, view.session], mission && [`The mission ${mission.name}`]].filter(Boolean);
  steps.forEach(([label, ...place], index) => {
    const here = index === steps.length - 1;
    makeButton(label, () => here || zoomTo(...place), { "aria-current": here && "true", "data-field": `step ${index}` }, nav);
  });
}

function drawMap() {
  const ship = findShip(view.session), planet = fleet.planets.find(({ name }) => name === view.planet);
  const ships = fleet.ships.map(({ session_id, name, repo, state, orders, mission }) => [session_id, name, repo, state, orders, findMission(mission)?.name, countKinds(listShipMessages(session_id))]);
  findElement("map").toggleAttribute("data-flying", ship?.state === "underway");
  redrawElement("trail", [view.planet, ship?.name, findMission(view.mission)?.name], drawTrail);
  const machine = countKinds(fleet.messages.filter(message => findRepo(message) === MACHINE_PLACE));
  redrawElement("scene", [view.planet, view.session, fleet.planets, ships, machine], container => {
    const scene = makeElement("div", { class: "scene" }, container);
    if (zoomMove) {
      scene.dataset.zoom = zoomMove.way;
      scene.style.setProperty("transform-origin", zoomMove.origin);
    }
    if (ship) drawShipCloseUp(scene, planet, ship);
    else if (planet) drawPlanetShips(scene, planet);
    else drawAllPlanets(scene);
  });
  if (zoomMove) {
    const scene = findElement("scene");
    scene.scrollLeft = planet ? (scene.scrollWidth - scene.clientWidth) / 2 : 0;
    zoomMove = null;
  }
}

function startZoom(planet, session) {
  const depth = (planet ? 1 : 0) + (session ? 1 : 0), from = (view.planet ? 1 : 0) + (view.session ? 1 : 0);
  const index = fleet.planets.findIndex(({ name }) => name === (planet || view.planet));
  const [left, top] = placePlanet(Math.max(index, 0), fleet.planets.length);
  zoomMove = { way: depth >= from ? "in" : "out", origin: `${left}% ${top}%` };
}
