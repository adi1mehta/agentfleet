const missionForm = { what: "", name: "", named: false, repos: [], pictures: [], error: "", sending: false, saving: 0 };

/** A mission's name from the first words of what it's for, until you type one yourself. */
function suggestMissionName(what) {
  const words = what.trim().split(/\n|[.!?](?:\s|$)/)[0].split(/\s+/).slice(0, 8).join(" ").replace(/[,:;]+$/, "").slice(0, 60);
  return words.charAt(0).toUpperCase() + words.slice(1);
}

function openMissionForm() {
  Object.assign(missionForm, { what: "", name: "", named: false, repos: [], pictures: [], error: "", sending: false });
  drawMissionForm();
  findElement("mission-form").showModal();
  findElement("mission-what").focus();
}

async function attachMissionPictures(event) {
  const files = listEventPictures(event);
  if (!files.length) return;
  event.preventDefault();
  const { pictures } = missionForm;
  missionForm.saving += 1;
  drawMissionForm();
  const { saved, refused } = await savePictures(files);
  missionForm.saving -= 1;
  pictures.push(...saved);
  if (refused) missionForm.error = REFUSED_PICTURE;
  drawMissionForm();
}

async function startMission() {
  const { what, name, repos, pictures } = missionForm;
  if (!what.trim() || !name.trim() || !repos.length) {
    missionForm.error = "Say what it's for, give it a name and pick at least one repo.";
    drawMissionForm();
    return;
  }
  Object.assign(missionForm, { sending: true, error: "" });
  drawMissionForm();
  const response = await callBridge("/api/missions", { what, name, repos, attachments: pictures.map(({ path }) => path) }).catch(() => null);
  missionForm.sending = false;
  if (!response?.ok) {
    missionForm.error = !response ? "The bridge didn't answer. Try again."
      : response.status === 409 ? `A mission called ${name.trim()} is open. Give this one another name.`
      : "The bridge refused that. Reload the page and try again.";
    drawMissionForm();
    return;
  }
  findElement("mission-form").close();
  const { id } = await response.json();
  await refreshBridge();
  pickMission(`m${id}`);
}

function drawRepoChoices(parent) {
  const choices = makeElement("div", { class: "repo-choices", role: "group", "aria-labelledby": "mission-repos" }, parent);
  for (const { name, folder } of fleet.repos) {
    const picked = missionForm.repos.indexOf(folder);
    makeButton(picked === 0 ? `${name}, the lead starts here` : name, () => {
      missionForm.repos = picked < 0 ? [...missionForm.repos, folder] : missionForm.repos.filter(repo => repo !== folder);
      drawMissionForm();
    }, { "aria-pressed": String(picked >= 0), title: folder, "data-field": `repo ${folder}` }, choices);
  }
  if (!fleet.repos.length) makeElement("p", { class: "hint", text: "No repo yet: open Claude Code in one from a terminal first." }, parent);
}

function drawMissionForm() {
  const form = findElement("mission-form"), focused = document.activeElement?.id;
  form.replaceChildren();
  const bar = makeElement("div", { class: "form-bar" }, form);
  makeElement("h2", { id: "mission-form-title", text: "New mission" }, bar);
  makeButton("×", () => form.close(), { "aria-label": "Close", "data-field": "close-form" }, bar);

  makeElement("label", { for: "mission-what", text: "What it's for" }, form);
  const what = makeElement("textarea", { id: "mission-what", class: "typed", rows: 4, "data-field": "mission-what" }, form);
  what.value = missionForm.what;
  what.addEventListener("input", () => {
    missionForm.what = what.value;
    if (!missionForm.named) findElement("mission-name").value = missionForm.name = suggestMissionName(what.value);
  });

  makeElement("p", { id: "mission-repos", class: "label", text: "Repos" }, form);
  drawRepoChoices(form);
  const start = missionForm.repos[0] ? `The lead starts in ${missionForm.repos[0]}.` : "The lead starts in the first one you pick.";
  makeElement("p", { class: "hint", text: `Repos you have opened Claude Code in. ${start}` }, form);

  makeElement("label", { for: "mission-name", text: "Name" }, form);
  const name = makeElement("input", { id: "mission-name", type: "text", maxlength: 200, "data-field": "mission-name" }, form);
  name.value = missionForm.name;
  name.addEventListener("input", () => Object.assign(missionForm, { name: name.value, named: Boolean(name.value.trim()) }));

  const drop = makeElement("div", { class: "picture-drop", "data-field": "mission-pictures" }, form);
  makeElement("p", { class: "hint", text: "Paste or drop screenshots anywhere here. The bridge keeps them where only you can read them, and gives the lead their paths." }, drop);
  drawPictures(missionForm.pictures, drop, index => {
    missionForm.pictures.splice(index, 1);
    drawMissionForm();
  });

  if (missionForm.error) makeElement("p", { class: "form-error", role: "alert", text: missionForm.error }, form);
  const actions = makeElement("div", { class: "actions" }, form);
  makeElement("p", { class: "hint", text: "The bridge starts the lead in the background, and it joins the strip within seconds." }, actions);
  makeButton("Cancel", () => form.close(), { "data-field": "cancel-mission" }, actions);
  const label = missionForm.sending ? "Starting…" : missionForm.saving ? "Saving screenshots…" : "Start mission";
  makeButton(label, startMission, { class: "primary", disabled: Boolean(missionForm.sending || missionForm.saving) && "", "data-field": "start-mission" }, actions);
  if (focused) findElement(focused)?.focus();
}

findElement("new-mission").addEventListener("click", openMissionForm);
for (const kind of ["paste", "drop"]) findElement("mission-form").addEventListener(kind, attachMissionPictures);
findElement("mission-form").addEventListener("dragover", event => event.preventDefault());
