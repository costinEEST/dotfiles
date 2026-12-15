// Leftover cleaner page: choose → scan → review and remove. Plain DOM, no framework, no network beyond this server.

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
const STORE = "leftover-cleaner:choices";
const PAGE_SIZE = 50;

const state = {
  config: null,
  items: [],
  byId: new Map(),
  selected: new Set(),
  removed: new Set(),
  sessionRemoved: [], // every item removed since the page opened, across scans
  sessionUnlogged: [], // removed, but the log couldn't record it
  busy: false,
  deleting: false,
  scanned: false, // results are on the page, so browser Back and Forward can return to them
  abandoned: false, // the scan was left with browser Back: keep its results without jumping to them
  finished: false,
  rows: new Map(), // item id → its table row, made once per scan
  filter: "", // show only locations containing this
  refreshers: [], // bring each section's Select all count up to date
  pending: [], // the items the open dialog is about
  pendingScope: false, // the open dialog is system prune's own confirmation
};

// ---------- helpers ----------

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === false || v == null) continue;
    if (k === "class") node.className = v;
    else if (k === "text") node.textContent = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) if (c != null) node.append(c);
  return node;
}

function size(n) {
  if (n == null) return "size unknown";
  const units = ["B", "kB", "MB", "GB", "TB"];
  let i = 0;
  let v = n;
  while (v >= 1000 && i < units.length - 1) { v /= 1000; i++; }
  return i === 0 ? `${v} B` : `${v.toFixed(v < 10 ? 1 : 0)} ${units[i]}`;
}

function total(items) {
  return items.reduce((s, i) => s + (i.size || 0), 0);
}

// The size of some items, saying so when some sizes are unknown (a tool may not report one): never 0 B for unknown.
// In a sentence ("Deleting freed …") the known total is "about"; as a label it is the bare figure.
function amount(items, sentence = false) {
  const known = items.filter((i) => i.size != null);
  const unknown = items.length - known.length;
  if (items.length && !known.length) return sentence ? "an unknown amount" : "size unknown";
  const figure = size(total(known));
  if (unknown) return `at least ${figure}, plus ${plural(unknown, "item")} of unknown size`;
  return sentence ? `about ${figure}` : figure;
}

function plural(n, one, many = one + "s") {
  return `${n.toLocaleString()} ${n === 1 ? one : many}`;
}

function shortPath(p) {
  const home = state.config?.home;
  let out = p;
  if (home && (p === home || p.startsWith(home + "/") || p.startsWith(home + "\\"))) out = "~" + p.slice(home.length);
  return out.replaceAll("\n", "⏎");
}

function label(item) {
  return item.path ? shortPath(item.path) : item.label;
}

function announce(text) {
  const region = $("#announcer");
  region.textContent = "";
  // A short delay so the change is announced even when the same text repeats.
  setTimeout(() => { region.textContent = text; }, 150);
}

function setTitle(stage) {
  document.title = `${stage} – Leftover cleaner`;
}

async function api(path, body) {
  const options = body === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  };
  const response = await fetch(`api/${path}`, options);
  const data = response.headers.get("Content-Type")?.includes("json") ? await response.json() : await response.text();
  return { ok: response.ok, status: response.status, data };
}

function kindInfo(id) {
  if (id === "pattern") {
    return { id, label: "Your names", hint: "Matches for the names you typed.", restore: "", group: "library" };
  }
  return state.config.kinds.find((k) => k.id === id) || { id, label: id, hint: "", restore: "" };
}

// ---------- 1. choose ----------

function buildKindGroups() {
  const host = $("#kind-groups");
  for (const group of state.config.groups) {
    const kinds = state.config.kinds.filter((k) => k.group === group.id);
    const fs = el("fieldset", { "aria-describedby": `group-${group.id}-hint` },
      el("legend", { text: group.label }),
      el("p", { class: "hint", id: `group-${group.id}-hint`, text: group.hint }),
      el("div", { class: "group-tools" },
        el("button", { type: "button", class: "small", onclick: () => setGroup(group.id, true) },
          "Select all", el("span", { class: "visually-hidden", text: ` in ${group.label}` })),
        el("button", { type: "button", class: "small", onclick: () => setGroup(group.id, false) },
          "Select none", el("span", { class: "visually-hidden", text: ` in ${group.label}` }))),
      kinds.map((k) => el("div", { class: "choice" },
        el("input", { type: "checkbox", id: `kind-${k.id}`, name: "kinds", value: k.id, checked: k.default,
          "aria-describedby": `kind-${k.id}-hint`, "data-group": group.id }),
        el("label", { for: `kind-${k.id}`, text: k.label }),
        el("p", { class: "hint", id: `kind-${k.id}-hint`, text: k.hint }))));
    host.append(fs);
  }
}

function setGroup(groupId, on) {
  for (const box of $$(`input[name="kinds"][data-group="${groupId}"]`)) box.checked = on;
  save();
}

function readForm() {
  const form = $("#scan-form");
  const data = new FormData(form);
  return {
    where: data.get("where"),
    folders: data.get("folders") || "",
    skip: data.get("skip") || "",
    patterns: data.get("patterns") || "",
    kinds: data.getAll("kinds"),
    min_size: Number(data.get("min_size") || 0),
    min_age: Number(data.get("min_age") || 0),
  };
}

function defaults() {
  return { where: "home", folders: "", skip: "", patterns: "", min_size: 10000000, min_age: 0,
    kinds: state.config.kinds.filter((k) => k.default).map((k) => k.id) };
}

function save() {
  try { localStorage.setItem(STORE, JSON.stringify(readForm())); } catch { /* storage may be off */ }
}

function restore() {
  let saved;
  try { saved = JSON.parse(localStorage.getItem(STORE) || "null"); } catch { saved = null; }
  // Options given to `serve` replace what was saved from last time, one choice at a time.
  const given = state.config.prefill || {};
  if (Object.keys(given).length) saved = { ...(saved || defaults()), ...given };
  if (!saved) return;
  const form = $("#scan-form");
  for (const name of ["folders", "skip", "patterns"]) form.elements[name].value = saved[name] || "";
  for (const name of ["where", "min_size", "min_age"]) {
    const radio = $$(`input[name="${name}"]`).find((r) => r.value === String(saved[name]));
    if (radio) radio.checked = true;
  }
  if (Array.isArray(saved.kinds)) {
    for (const box of $$('input[name="kinds"]')) box.checked = saved.kinds.includes(box.value);
  }
}

// The same rules as guard.folder_hint on the server, so the hint comes as soon as you leave the box.
function folderHint(line) {
  const raw = line.trim();
  if (!raw) return "";
  const example = state.config.suggested[0] || "~/Desktop/github";
  const name = raw.replace(/[\\/]+$/, "").split(/[\\/]/).pop();
  const kind = state.config.kinds.find((k) => k.names.includes(name));
  if (kind) {
    const group = state.config.groups.find((g) => g.id === kind.group);
    return `“${raw}” is a kind of leftover, not a folder to look in. To find every ${name} folder, tick ` +
      `“${kind.label}” under “${group.label}”, and type here the folder that holds your projects, ` +
      `such as ${example}, or choose My home folder.`;
  }
  if (!/^(~|\/|\\|[A-Za-z]:[\\/])/.test(raw)) {
    return `“${raw}” is a relative path, and the cleaner doesn't know which folder it starts from. ` +
      `Start it with ~/ or /, such as ${example}.`;
  }
  return "";
}

function checkFolders() {
  const box = $("#folders");
  const hints = box.value.split("\n").map(folderHint).filter(Boolean);
  if (!hints.length) return;
  const error = $("#folders-error");
  error.textContent = hints.join(" ");
  error.hidden = false;
  box.setAttribute("aria-invalid", "true"); // read with the box, through aria-describedby
}

const FIELD_FOR = { folders: "folders", skip: "skip", patterns: "patterns", kinds: null, form: null };

function clearErrors() {
  $("#error-summary").hidden = true;
  for (const p of $$(".error")) { p.hidden = true; p.textContent = ""; }
  for (const f of $$("[aria-invalid]")) f.removeAttribute("aria-invalid");
}

function showErrors(errors) {
  clearErrors();
  const list = $("#error-summary ul");
  list.replaceChildren();
  for (const [field, message] of Object.entries(errors)) {
    let target = FIELD_FOR[field] ? $(`#${FIELD_FOR[field]}`) : null;
    if (field === "kinds") target = $('input[name="kinds"]');
    const inline = $(`#${field}-error`);
    if (inline) { inline.textContent = message; inline.hidden = false; }
    if (target && field !== "kinds") target.setAttribute("aria-invalid", "true");
    const item = target
      ? el("a", { href: `#${target.id}`, onclick: (e) => { e.preventDefault(); target.focus(); } }, message)
      : document.createTextNode(message);
    list.append(el("li", {}, item));
  }
  const summary = $("#error-summary");
  summary.hidden = false;
  summary.focus();
}

function showChoose() {
  for (const id of ["#scan", "#results", "#action-bar", "#skip-link", "#finished"]) $(id).hidden = true;
  $("#choose").hidden = false;
  setTitle("Choose what to look for");
  $("#choose-heading").setAttribute("tabindex", "-1");
  $("#choose-heading").focus();
}

function showResultsStage() {
  for (const id of ["#scan", "#choose", "#finished"]) $(id).hidden = true;
  $("#results").hidden = false;
  $("#action-bar").hidden = state.items.length === 0;
  $("#skip-link").hidden = false;
  setTitle(`${plural(state.items.length, "leftover")} found`);
  $("#results-heading").focus();
}

// Browser Back and Forward move between the stages: choose, scan, results.
function onHistory(event) {
  if (state.finished) {
    history.pushState({ stage: "finished" }, ""); // the server has stopped: there is nothing to go back to
    return;
  }
  if (state.deleting) {
    history.pushState({ stage: "results" }, "");
    announce("Wait until removing has finished.");
    return;
  }
  const stage = event.state?.stage;
  if ((stage === "results" || stage === "scan") && state.scanned && !state.busy) { // a scan left with Back has finished
    showResultsStage();
    return;
  }
  if (state.busy) { // left a running scan: stop it
    state.abandoned = true;
    api("scan/stop", {});
  }
  showChoose();
}

async function startScan(event) {
  event.preventDefault();
  if (state.busy) return;
  save();
  const button = $("#scan-button");
  button.setAttribute("aria-disabled", "true");
  const { ok, data } = await api("scan", readForm());
  button.removeAttribute("aria-disabled");
  if (!ok) {
    showErrors(data.errors || { form: String(data) });
    return;
  }
  clearErrors();
  state.busy = true;
  state.abandoned = false;
  history.pushState({ stage: "scan" }, "");
  $("#choose").hidden = true;
  $("#results").hidden = true;
  $("#action-bar").hidden = true;
  $("#skip-link").hidden = true;
  $("#scan").hidden = false;
  $("#scan-status").textContent = `Looking in ${data.roots.map(shortPath).join(", ")}…`;
  setTitle("Scanning");
  $("#scan-heading").focus();
  poll();
}

async function poll() {
  const { data } = await api("scan");
  const p = data.progress;
  if (p) {
    $("#scan-status").textContent =
      `${p.phase[0].toUpperCase() + p.phase.slice(1)}: looked in ${plural(p.folders, "folder")}, found ${plural(p.found, "leftover")}, ${size(p.bytes)}.`;
    $("#scan-current").textContent = p.current ? `Now in ${shortPath(p.current)}` : "";
  }
  if (data.running) {
    setTimeout(poll, 500);
    return;
  }
  state.busy = false;
  if (state.abandoned) { // Back was pressed during the scan: keep the results for Forward, stay on the choices
    state.abandoned = false;
    fillResults(data);
    return;
  }
  history.replaceState({ stage: "results" }, "");
  fillResults(data);
  showResultsStage();
}

// ---------- 3. review ----------

function fillResults(data) {
  state.items = data.items || [];
  state.byId = new Map(state.items.map((i) => [i.id, i]));
  state.selected.clear();
  state.removed.clear();
  // One row per item, made once: views and the filter move these rows, so a checkbox, a status line or focus
  // inside a row survives them. A row behind "Show more" exists too, so removing it can update it.
  state.rows = new Map(state.items.map((i) => [i.id, row(i)]));
  state.filter = "";
  $("#filter").value = "";
  const stopped = data.progress?.phase === "cancelled";
  const heading = $("#results-heading");
  heading.textContent = `3. ${stopped ? "Found before you stopped the scan" : "What was found"}: ` +
    `${plural(state.items.length, "leftover")}, ${amount(state.items)}`;
  $("#results-summary").textContent = data.error ||
    (state.items.length
      ? `The scan took ${data.seconds < 1 ? "less than a second" : `${Math.round(data.seconds)} seconds`}. Select what to remove, then press Remove selected.`
      : "Nothing matched your choices. Try a smaller minimum size, more kinds or other folders.");
  $("#size-meaning").hidden = state.items.length === 0;
  const notes = $("#notes");
  notes.replaceChildren(...(data.progress?.notes || []).map((n) => el("li", { text: n })));
  fillUnread(data.progress);
  $(".view-tools").hidden = state.items.length === 0;
  state.scanned = true;
  render();
  updateSelection();
}

// The folders the scan couldn't list: whatever is in them wasn't looked at, so an empty result may not mean empty.
function fillUnread(progress) {
  const host = $("#unread");
  const count = progress?.unread_count || 0;
  host.replaceChildren();
  if (!count) return;
  const shown = progress.unread || [];
  host.append(el("details", { class: "unread" },
    el("summary", { text: `The scan couldn't read ${plural(count, "folder")}, so what is in ${count === 1 ? "it" : "them"} wasn't looked at` }),
    el("p", { class: "hint", text: "Usually folders your user may not open, or that macOS protects until you allow access." }),
    el("ul", {}, shown.map((u) => el("li", {}, el("code", { text: shortPath(u) })))),
    count > shown.length ? el("p", { text: `and ${plural(count - shown.length, "more")}.` }) : null));
}

function matches(item) {
  const f = state.filter.trim().toLowerCase();
  return !f || label(item).toLowerCase().includes(f) || (item.path || "").toLowerCase().includes(f);
}

// Lays out the sections for the view and the filter, moving the rows made by fillResults.
function render() {
  const view = $('input[name="view"]:checked').value;
  const visible = state.items.filter(matches);
  const groups = $("#groups");
  groups.replaceChildren();
  state.refreshers = [];
  if (view === "all") {
    const sorted = [...visible].sort((a, b) => (b.size ?? -1) - (a.size ?? -1));
    if (sorted.length) groups.append(groupSection("all", null, sorted));
  } else {
    const byKind = new Map();
    for (const item of visible) {
      if (!byKind.has(item.kind)) byKind.set(item.kind, []);
      byKind.get(item.kind).push(item);
    }
    for (const [kind, items] of byKind) groups.append(groupSection(kind, kindInfo(kind), items));
  }
  const status = $("#view-status");
  if (!state.items.length) status.textContent = "";
  else if (visible.length === state.items.length) {
    status.textContent = view === "all" ? `All ${plural(state.items.length, "leftover")}, largest first.` : `${plural(state.items.length, "leftover")} by kind.`;
  } else {
    status.textContent = `Showing ${visible.length.toLocaleString()} of ${plural(state.items.length, "leftover")}, ${amount(visible)}.`;
  }
  updateSelection();
}

function rowPart(id, selector) {
  return state.rows.get(id)?.querySelector(selector) || null;
}

function moveRow(tbody, node) {
  if (Object.hasOwn(Element.prototype, "moveBefore") && node.isConnected) tbody.moveBefore(node, null);
  else tbody.append(node);
}

function groupSection(key, k, items) {
  const id = `group-${key}`;
  const title = k ? k.label : "All leftovers";
  const section = el("section", { class: k ? "group" : "group all", "aria-labelledby": `${id}-title`, id },
    el("h3", { id: `${id}-title`, text: `${title}: ${plural(items.length, "item")}, ${amount(items)}` }),
    k?.hint ? el("p", { class: "hint", text: k.hint }) : null,
    k?.restore ? el("p", { class: "hint", text: `To get it back: ${k.restore}` }) : null);
  // The count is what can still be removed: refreshed with the selection, so it drops as rows are removed.
  const where = k ? ` in ${k.label}` : (state.filter.trim() ? " that match the filter" : "");
  const allWord = el("span");
  const tools = el("div", { class: "group-tools" },
    el("button", { type: "button", class: "small", onclick: () => selectGroup(items, true) },
      allWord, el("span", { class: "visually-hidden", text: where })),
    el("button", { type: "button", class: "small", onclick: () => selectGroup(items, false) },
      "Select none", el("span", { class: "visually-hidden", text: where })));
  state.refreshers.push(() => {
    const left = items.filter((i) => i.selectable && !i.alone && !state.removed.has(i.id)).length;
    tools.hidden = left === 0;
    allWord.textContent = `Select all ${left.toLocaleString()}`;
  });
  section.append(tools);
  const tbody = el("tbody");
  const table = el("table", {},
    el("caption", { id: `${id}-caption`, text: `${title}, largest first` }),
    el("thead", {}, el("tr", {},
      el("th", { scope: "col" }, el("span", { class: "visually-hidden", text: "Select" })),
      el("th", { scope: "col", text: "Location" }),
      el("th", { scope: "col", text: "Size" }),
      el("th", { scope: "col", text: "Last changed" }),
      el("th", { scope: "col", text: "How it is removed" }),
      el("th", { scope: "col" }, el("span", { class: "visually-hidden", text: "Action" })))),
    tbody);
  section.append(el("div", { class: "table-wrap", role: "region", tabindex: "0", "aria-labelledby": `${id}-caption` }, table));
  let shown = 0;
  const addRows = () => {
    const slice = items.slice(shown, shown + PAGE_SIZE);
    for (const item of slice) moveRow(tbody, state.rows.get(item.id));
    shown += slice.length;
    return slice;
  };
  addRows();
  if (items.length > PAGE_SIZE) {
    const more = el("button", { type: "button", class: "show-more" });
    const label = () => `Show ${Math.min(PAGE_SIZE, items.length - shown)} more of ${items.length - shown} left in ${title}`;
    more.textContent = label();
    more.addEventListener("click", () => {
      const added = addRows();
      // The first new row's checkbox, or its location when it has none or it was removed (disabled can't take focus).
      (rowPart(added[0].id, "input[type=checkbox]:not(:disabled)") || rowPart(added[0].id, "th")).focus();
      if (shown >= items.length) more.remove();
      else more.textContent = label();
      updateSelection();
    });
    section.append(more);
  }
  return section;
}

function row(item) {
  const pathId = `path-${item.id}`;
  const howId = `how-${item.id}`;
  const date = item.newest ? new Date(item.newest * 1000) : null;
  const how = item.how === "trash" ? `As chosen above: ${state.config.trash} or permanently` : item.command;
  const tr = el("tr", { id: `row-${item.id}` },
    el("td", { class: "select" }, item.selectable && !item.alone
      ? el("label", {},
        el("input", { type: "checkbox", id: `select-${item.id}`, "aria-labelledby": `sel-word-${item.id} ${pathId}`,
          onchange: (e) => { e.target.checked ? state.selected.add(item.id) : state.selected.delete(item.id); updateSelection(); } }),
        el("span", { class: "visually-hidden", id: `sel-word-${item.id}`, text: "Select" }))
      : null),
    el("th", { scope: "row", id: pathId, tabindex: "-1" }, el("code", { text: label(item) }),
      el("div", { class: "row-kind", text: kindInfo(item.kind).label })),
    el("td", { class: "num", "data-label": "Size", text: size(item.size) }),
    el("td", { "data-label": "Last changed" }, date ? el("time", { datetime: date.toISOString(), text: date.toLocaleDateString(undefined, { dateStyle: "medium" }) }) : "—"),
    el("td", { id: howId, "data-label": "How it is removed" }, el("span", { class: "how", text: how }),
      item.note ? el("div", { class: "note", text: item.note }) : null,
      el("div", { class: "row-status", id: `status-${item.id}` })),
    el("td", { class: "action" }, item.selectable
      ? el("button", { type: "button", class: "small", id: `del-${item.id}`, "aria-labelledby": `del-word-${item.id} ${pathId}`,
        onclick: (e) => { if (e.currentTarget.getAttribute("aria-disabled") !== "true") confirmRemove([item]); } },
        el("span", { id: `del-word-${item.id}`, text: "Remove" }))
      : null));
  return tr;
}

function selectGroup(items, on) {
  for (const item of items) {
    if (!item.selectable || item.alone || state.removed.has(item.id)) continue;
    const box = rowPart(item.id, "input[type=checkbox]");
    if (on) state.selected.add(item.id); else state.selected.delete(item.id);
    if (box) box.checked = on;
  }
  updateSelection();
}

// Selected rows that aren't on the page now: hidden by the filter, or behind a Show more button.
function selectedOutOfView() {
  return [...state.selected].filter((id) => !state.rows.get(id)?.isConnected).length;
}

function updateSelection() {
  for (const refresh of state.refreshers) refresh();
  const items = [...state.selected].map((id) => state.byId.get(id));
  let text = items.length ? `${plural(items.length, "item")} selected, ${amount(items)}` : "Nothing selected";
  const away = selectedOutOfView();
  if (away) text += `. ${away.toLocaleString()} of them ${away === 1 ? "isn't" : "aren't"} shown on the page; the confirmation lists every one`;
  $("#selection-summary").textContent = text;
  const btn = $("#delete-selected");
  btn.textContent = items.length ? `Remove ${plural(items.length, "selected item")} (${amount(items)})…` : "Remove selected…";
  btn.setAttribute("aria-disabled", items.length ? "false" : "true");
}

function mode() {
  return $('input[name="mode"]:checked').value;
}

function openDialog({ title, how, list, space, warn, ack, button }) {
  $("#confirm-title").textContent = title;
  $("#confirm-how").textContent = how;
  $("#confirm-list").replaceChildren(...(list ? [list] : []));
  $("#confirm-space").textContent = space;
  const warnEl = $("#confirm-warn");
  warnEl.textContent = warn || "";
  warnEl.hidden = !warn;
  const box = $("#ack");
  box.checked = false;
  box.required = Boolean(ack);
  $("#ack-wrap").hidden = !ack;
  if (ack) $("#ack-label").textContent = ack;
  $("#confirm-button").textContent = button;
  const dialog = $("#confirm");
  dialog.returnValue = "";
  dialog.showModal();
}

// system prune decides what it removes when it runs, so it is confirmed on its own and says so.
function confirmPrune(item) {
  state.pending = [item];
  state.pendingScope = true;
  openDialog({
    title: `Run ${item.command}?`,
    how: item.scope,
    list: null,
    space: `At scan time it would free at least ${size(item.size)}. What it frees is known only when it has run.`,
    warn: "Check that no stopped container holds work you want to keep.",
    ack: "I understand it removes everything listed above that is unused when it runs",
    button: "Run system prune",
  });
}

function confirmRemove(items) {
  if (!items.length || state.busy) return;
  if (items.some((i) => i.alone)) {
    if (items.length === 1) confirmPrune(items[0]);
    return;
  }
  state.pending = items;
  state.pendingScope = false;
  const m = mode();
  const trashName = state.config.trash;
  const files = items.filter((i) => i.how === "trash");
  const tools = items.filter((i) => i.how !== "trash");
  const verb = m === "permanent" ? "Delete" : "Remove";
  $("#confirm-title").textContent = `${verb} ${plural(items.length, "item")} (${amount(items)})?`;
  const how = [];
  if (files.length) {
    how.push(m === "permanent"
      ? `${plural(files.length, "file or folder", "files and folders")} will be deleted permanently.`
      : `${plural(files.length, "file or folder", "files and folders")} will be moved to the ${trashName}.`);
  }
  if (tools.length) how.push(`${plural(tools.length, "item")} will be removed with the tool's own command.`);
  const away = items.filter((i) => !state.rows.get(i.id)?.isConnected).length;
  if (away) how.push(`${away.toLocaleString()} of them ${away === 1 ? "isn't" : "aren't"} shown on the page now (hidden by the filter or behind Show more): check the list below.`);
  $("#confirm-how").textContent = how.join(" ");

  const list = el("ul", {}, items.map((i) => el("li", {},
    el("code", { text: label(i) }), ` – ${size(i.size)}`,
    i.how !== "trash" ? ` – runs ${i.command}` : "",
    i.note ? ` (${i.note})` : "")));
  const host = $("#confirm-list");
  // Open when some aren't on the page, so they can be checked before confirming.
  host.replaceChildren(items.length > 10 ? el("details", { open: away > 0 }, el("summary", { text: `Show all ${items.length}` }), list) : list);

  const space = [];
  if (files.length && m === "trash") space.push(`${amount(files)} goes to the ${trashName}: the space is freed when you empty it.`);
  if (files.length && m === "permanent") space.push(`This frees ${amount(files, true)}.`);
  if (tools.length) space.push(`The tools free ${amount(tools, true)}.`);
  $("#confirm-space").textContent = space.join(" ");

  const warnings = new Set(items.map((i) => kindInfo(i.kind)).filter((k) => k.id === "volumes")
    .map(() => "Volumes hold data such as databases. Removing one loses that data for good."));
  if (items.some((i) => i.kind === "venv")) warnings.add("Tools installed in a virtual environment stop working until you make it again.");
  const warn = $("#confirm-warn");
  warn.textContent = [...warnings].join(" ");
  warn.hidden = warnings.size === 0;

  const permanent = m === "permanent" && files.length > 0;
  openDialog({
    title: $("#confirm-title").textContent,
    how: $("#confirm-how").textContent,
    list: host.firstElementChild,
    space: $("#confirm-space").textContent,
    warn: warn.textContent,
    ack: permanent ? "I understand this can't be undone" : "",
    button: permanent
      ? `Delete ${plural(items.length, "item")} permanently`
      : files.length ? `Move ${plural(items.length, "item")} to the ${trashName}` : `Remove ${plural(items.length, "item")}`,
  });
}

// What removing these did to free space, by how each was removed. Sizes were measured at scan time.
function freedText(removed) {
  const by = (how) => removed.filter((i) => i.removedAs === how);
  const parts = [];
  const trash = by("trash");
  const gone = by("permanent");
  const tools = by("tool");
  if (gone.length) parts.push(`Deleting freed ${amount(gone, true)}.`);
  if (trash.length) parts.push(`${amount(trash)} went to the ${state.config.trash}: that space is freed when you empty it.`);
  if (tools.length) parts.push(`The tools' own commands removed ${amount(tools, true)}; what they freed may differ, as shared layers and files in use stay.`);
  return parts.join(" ");
}

async function runRemovals(items, scopeConfirmed = false) {
  state.busy = true;
  state.deleting = true;
  const m = mode();
  const progress = $("#delete-progress");
  const results = { done: [], failed: [], unlogged: [] };
  let n = 0;
  for (const item of items) {
    n++;
    progress.textContent = `Removing ${n} of ${items.length}: ${label(item)}`;
    const status = rowPart(item.id, ".row-status");
    status.className = "row-status";
    status.textContent = "Removing…";
    let res;
    try {
      res = (await api("delete", { id: item.id, mode: m, scope_confirmed: scopeConfirmed })).data;
    } catch (err) {
      res = { status: "failed", message: String(err) };
    }
    status.className = `row-status status-${res.status}`;
    status.textContent = res.message;
    if (res.log_error) {
      // The removal happened; only the record of it is missing. Say both, separately.
      results.unlogged.push(item);
      state.sessionUnlogged.push(item);
      status.after(el("div", { class: "row-status status-failed", text: res.log_error }));
    }
    if (res.status === "done") {
      results.done.push(item);
      state.sessionRemoved.push({ ...item, removedAs: item.how === "trash" ? m : "tool" });
      state.removed.add(item.id);
      state.selected.delete(item.id);
      state.rows.get(item.id).classList.add("removed");
      const box = rowPart(item.id, "input[type=checkbox]");
      if (box) { box.checked = false; box.disabled = true; }
      const btn = rowPart(item.id, `#del-${item.id}`);
      if (btn) { btn.setAttribute("aria-disabled", "true"); rowPart(item.id, `#del-word-${item.id}`).textContent = "Removed"; }
    } else {
      results.failed.push(item);
    }
  }
  state.busy = false;
  state.deleting = false;
  progress.textContent = "";
  updateSelection();
  const done = results.done.map((i) => ({ ...i, removedAs: i.how === "trash" ? m : "tool" }));
  let text = done.length ? `Removed ${plural(done.length, "item")}. ${freedText(done)}` : "Nothing removed.";
  if (results.failed.length) text += ` ${plural(results.failed.length, "item")} not removed: the reason is in its row.`;
  if (results.unlogged.length) text += ` ${plural(results.unlogged.length, "removal")} couldn't be written to the log: see the row.`;
  announce(text);
  progress.textContent = text;
}

// ---------- finish ----------

async function finish() {
  if (state.busy) return;
  await api("finish", {});
  state.finished = true;
  history.pushState({ stage: "finished" }, "");
  $("#choose").hidden = true;
  $("#scan").hidden = true;
  $("#results").hidden = true;
  $("#action-bar").hidden = true;
  $("#skip-link").hidden = true;
  $("#finished").hidden = false;
  const removed = state.sessionRemoved;
  let summary = removed.length
    ? `This session removed ${plural(removed.length, "item")}. ${freedText(removed)}`
    : "Nothing was removed.";
  const unlogged = state.sessionUnlogged;
  if (unlogged.length) {
    summary += ` ${plural(unlogged.length, "removal")} couldn't be written to the log. These items may be missing from report: ` +
      unlogged.map(label).join(", ") + ".";
  }
  $("#finished-summary").textContent = summary;
  setTitle("Finished");
  $("#finished-heading").focus();
}

// ---------- start ----------

async function init() {
  const { ok, data } = await api("config");
  if (!ok) {
    document.body.textContent = "The cleaner isn't running any more. Start it again from your agent.";
    return;
  }
  state.config = data;
  $("#home-path").textContent = data.home;
  for (const span of $$(".trash-name")) span.textContent = data.trash;
  if (data.suggested.length) {
    $("#folders-suggest").textContent = `Folders with projects here: ${data.suggested.join(", ")}.`;
  }
  buildKindGroups();
  restore();
  setTitle("Choose what to look for");

  const form = $("#scan-form");
  form.addEventListener("submit", startScan);
  form.addEventListener("change", save);
  $("#folders").addEventListener("change", checkFolders); // on leaving the box after a change, not while typing
  $("#folders").addEventListener("input", (e) => {
    if (e.target.value.trim()) $("#where-folders").checked = true;
    if (e.target.getAttribute("aria-invalid")) { e.target.removeAttribute("aria-invalid"); $("#folders-error").hidden = true; }
  });
  for (const id of ["skip", "patterns"]) {
    $(`#${id}`).addEventListener("input", (e) => {
      if (e.target.getAttribute("aria-invalid")) { e.target.removeAttribute("aria-invalid"); $(`#${id}-error`).hidden = true; }
    });
  }
  $("#stop-scan").addEventListener("click", () => {
    api("scan/stop", {});
    $("#scan-status").textContent = "Stopping…";
  });
  $("#scan-again").addEventListener("click", () => {
    history.pushState({ stage: "choose" }, "");
    showChoose();
  });
  history.replaceState({ stage: "choose" }, "");
  window.addEventListener("popstate", onHistory);
  $("#start-command").textContent = data.start_command;
  $("#copy-command").addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(data.start_command);
      announce("Copied the command.");
    } catch {
      announce("Couldn't copy: select the command and copy it yourself.");
    }
  });
  $("#delete-selected").addEventListener("click", (e) => {
    if (e.currentTarget.getAttribute("aria-disabled") === "true") {
      announce("Nothing is selected. Select items in the tables first.");
      return;
    }
    confirmRemove([...state.selected].map((id) => state.byId.get(id)));
  });
  $("#finish").addEventListener("click", finish);
  for (const radio of $$('input[name="view"]')) radio.addEventListener("change", render);
  $("#filter").addEventListener("input", (e) => {
    state.filter = e.target.value;
    render();
  });
  const dialog = $("#confirm");
  dialog.addEventListener("close", () => {
    const choice = dialog.returnValue;
    dialog.returnValue = "";
    const items = state.pending;
    const scope = state.pendingScope;
    state.pending = [];
    state.pendingScope = false;
    if (choice === "confirm") runRemovals(items, scope);
  });
}

init();
