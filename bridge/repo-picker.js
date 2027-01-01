const SHOWN_REPOS = 50;
const GITHUB_PROBLEMS = {
  missing: "gh isn't installed, so the bridge can't read your repos from GitHub. Install the GitHub CLI, run gh auth login, then open this form again.",
  "signed out": "gh is signed out. Run gh auth login in a terminal, then open this form again.",
  "no answer": "GitHub didn't answer.",
};
const github = { repos: [], problem: null, read_at: null, reading: true };

const findGithubRepo = repo => github.repos.find(known => known.repo === repo);

/** Asks the bridge for the repos, and again until it has read GitHub's list, while the form is open. */
async function loadRepos(form, redraw) {
  const response = await callBridge("/api/repos").catch(() => null);
  if (!response?.ok || !form.open) return;
  const found = await response.json(), shown = JSON.stringify([github.repos, describeGithubProblem()]);
  Object.assign(github, found);
  if (shown !== JSON.stringify([github.repos, describeGithubProblem()])) {
    const { selectionStart, selectionEnd } = document.activeElement;
    redraw();
    // The list can come while you type in the middle of a field.
    if (typeof selectionStart === "number") document.activeElement.setSelectionRange?.(selectionStart, selectionEnd);
  }
  if (github.reading) setTimeout(() => form.open && loadRepos(form, redraw), 1000);
}

function describeGithubProblem() {
  if (!github.problem) return github.reading && !github.repos.length ? "Reading your repos from GitHub…" : "";
  const kept = github.read_at ? ` The list is from ${new Date(github.read_at * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" })}.` : "";
  return GITHUB_PROBLEMS[github.problem] + kept;
}

function drawRepoName(repo, parent) {
  const [owner, name] = repo.split("/");
  makeElement("b", { text: name }, parent);
  makeElement("small", { text: owner }, parent);
}

function drawRepoSearch(picker, parent) {
  const box = makeElement("div", { class: "repo-search" }, parent);
  const search = makeElement("input", {
    id: "repo-search", type: "text", role: "combobox", autocomplete: "off", spellcheck: "false", placeholder: "Search your repos",
    "aria-label": "Search your repos", "aria-autocomplete": "list", "aria-expanded": "true", "aria-controls": "repo-options",
  }, box);
  search.value = picker.words;
  const list = makeElement("ul", { id: "repo-options", role: "listbox", "aria-label": "Repos" }, box);
  const more = makeElement("p", { class: "hint", role: "status" }, box);
  let found = [];
  const pick = repo => {
    Object.assign(picker, { picked: [...picker.picked, repo.repo], searching: false });
    picker.redraw();
    (findElement("add-repo") || picker.next())?.focus();
  };
  const choose = index => {
    picker.chosen = index;
    [...list.children].forEach((row, place) => row.setAttribute("aria-selected", String(place === index)));
    list.children[index]?.scrollIntoView({ block: "nearest" });
    if (found[index]) search.setAttribute("aria-activedescendant", `repo-option-${index}`);
    else search.removeAttribute("aria-activedescendant");
  };
  const drawOptions = () => {
    const words = picker.words.toLowerCase().split(/\s+/);
    const all = github.repos.filter(({ repo }) => !picker.picked.includes(repo) && words.every(word => repo.toLowerCase().includes(word)));
    found = all.slice(0, SHOWN_REPOS);
    list.replaceChildren();
    found.forEach((repo, index) => {
      const row = makeElement("li", { id: `repo-option-${index}`, role: "option" }, list);
      drawRepoName(repo.repo, row);
      if (!repo.cloned) makeElement("small", { class: "not-here", text: "Not on this Mac" }, row);
      row.addEventListener("click", () => pick(repo));
    });
    more.textContent = all.length > found.length ? `${all.length - found.length} more. Type to narrow them.`
      : all.length ? "" : picker.words ? `No repo has "${picker.words}".` : "No repo to add.";
    choose(Math.min(picker.chosen, Math.max(found.length - 1, 0)));
  };
  search.addEventListener("input", () => {
    Object.assign(picker, { words: search.value, chosen: 0 });
    drawOptions();
  });
  search.addEventListener("keydown", event => {
    const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
    if (step && found.length) choose((picker.chosen + step + found.length) % found.length);
    else if (event.key === "Enter" && found[picker.chosen]) pick(found[picker.chosen]);
    else if (event.key === "Escape") closeRepoSearch(picker);
    else return;
    event.preventDefault();
  });
  drawOptions();
}

function closeRepoSearch(picker) {
  picker.searching = false;
  picker.redraw();
  findElement("add-repo")?.focus();
}

/**
 * The repos picked so far as chips, then Add a repo, which opens a search over your repos.
 * A picker holds `picked`, `limit`, `redraw` to draw its form again, and `next`, the field to go on to once the limit is reached.
 */
function drawRepoPicker(picker, label, parent, describePick = () => "") {
  const group = makeElement("div", { class: "repo-picker", role: "group", "aria-label": label }, parent);
  for (const repo of picker.picked) {
    const chip = makeElement("div", { class: "repo-chip" }, group), name = makeElement("span", {}, chip);
    drawRepoName(repo, name);
    if (describePick(repo)) makeElement("small", { text: describePick(repo) }, name);
    makeButton("×", () => {
      picker.picked = picker.picked.filter(other => other !== repo);
      picker.redraw();
      findElement("add-repo")?.focus();
    }, { "aria-label": `Remove ${repo}` }, chip);
  }
  if (picker.picked.length < picker.limit) {
    makeButton("Add a repo", () => {
      if (picker.searching) return void closeRepoSearch(picker);
      Object.assign(picker, { searching: true, words: "", chosen: 0 });
      picker.redraw();
      findElement("repo-search").focus();
    }, { id: "add-repo", class: "add-repo", "aria-expanded": String(picker.searching) }, group);
    if (picker.searching) drawRepoSearch(picker, parent);
  }
  if (describeGithubProblem()) makeElement("p", { class: "hint", role: "status", text: describeGithubProblem() }, parent);
  for (const { repo, folder } of picker.picked.map(findGithubRepo).filter(known => known && !known.cloned)) {
    makeElement("p", { class: "hint", text: `${repo} isn't on this Mac. Start clones it to ${folder}. Claude Code then asks you to trust the new folder once, and the page shows how.` }, parent);
  }
}

/** Why a start failed, with the command it asks for on a line of its own to copy. */
function drawStartError(error, parent) {
  const [, text, command] = error.match(/^([\s\S]*?)(?:\n(cd .+ && claude))?$/);
  makeElement("span", { class: "start-error", text }, parent);
  if (!command) return;
  const line = makeElement("span", { class: "start-command" }, parent);
  makeElement("code", { text: command }, line);
  const copy = makeButton("Copy", async () => {
    await navigator.clipboard.writeText(command);
    copy.textContent = "Copied";
  }, { "aria-label": "Copy the command" }, line);
}

const describeClones = clones => `Cloning ${clones.map(({ repo, folder }) => `${repo} to ${folder}`).join(" and ")}`;
