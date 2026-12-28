import { moment, syncClock } from "./time.js";
syncClock();
// Conversation registries admin (frontend/conversations.html, backend/api/conversation_admin.py).
//
// Edit the intentions, topics, opener patterns and moves the conversation system runs on, see what's wrong with
// them, look at what characters want from each other and what's open between them right now, and try a pair: what
// a conversation between two characters would be about at this moment.

const API = "/admin/conversations";
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const S = { data: null, catalogue: null, problems: [], usage: {}, docs: {}, sel: {}, filter: {}, live: null };

function toast(msg, err = false) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "toast" + (err ? " err" : "");
  t.style.display = "block";
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => { t.style.display = "none"; }, err ? 6000 : 2500);
}

async function api(method, path, body) {
  const r = await fetch(API + path, { method, headers: body ? { "Content-Type": "application/json" } : {},
                                     body: body ? JSON.stringify(body) : undefined });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) {
    const d = j.detail;
    const e = new Error(typeof d === "string" ? d : d?.text || r.statusText);
    e.problems = d?.problems || [];
    throw e;
  }
  return j;
}

async function reload() {
  const j = await api("GET", "");
  Object.assign(S, { data: j.data, catalogue: j.catalogue, problems: j.problems, usage: j.usage, docs: j.docs });
  renderBadge();
  renderOverview();
  for (const k of ["intentions", "topics", "patterns", "moves"]) renderList(k);
}

function renderBadge() {
  const e = S.problems.filter(p => p.level === "error").length, w = S.problems.length - e;
  const b = $("#probBadge");
  b.textContent = e ? `${e} error${e > 1 ? "s" : ""}, ${w} warning${w === 1 ? "" : "s"}` : w ? `ok · ${w} warning${w === 1 ? "" : "s"}` : "ok";
  b.className = "badge " + (e ? "err" : "ok");
}

// ── tabs ──────────────────────────────────────────────────────────────────────────────────────────────────────────────
function showTab(tab) {
  $$("#tabs button").forEach(b => b.classList.toggle("on", b.dataset.tab === tab));
  $$(".pane").forEach(p => p.classList.toggle("on", p.dataset.pane === tab));
  if (tab === "live" && !S.live) loadLive();
  if (tab === "try") renderTry();
  history.replaceState(null, "", "#" + tab + (S.sel[tab] ? "/" + encodeURIComponent(S.sel[tab]) : ""));
}
$$("#tabs button").forEach(b => b.addEventListener("click", () => showTab(b.dataset.tab)));

function open(kind, id) {
  S.sel[kind] = id;
  showTab(kind);
  renderList(kind);
  renderForm(kind, id);
}

// ── lists ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
function items(kind) {
  const d = S.data;
  if (kind === "patterns") return d.patterns.map(p => [p.id, p]);
  return Object.entries(d[kind]);
}

function probsFor(kind, id) {
  return S.problems.filter(p => p.where === `${kind}:${id}`);
}

function mark(kind, id) {
  const p = probsFor(kind, id);
  if (p.some(x => x.level === "error")) return ` <span class="status" style="color:var(--bad)">●</span>`;
  if (p.length) return ` <span class="status" style="color:var(--warn)">●</span>`;
  return "";
}

function renderList(kind) {
  const box = $(`[data-items="${kind}"]`);
  const f = (S.filter[kind] || "").toLowerCase();
  let rows = items(kind).filter(([id, o]) => !f || (id + " " + JSON.stringify(o)).toLowerCase().includes(f));
  let html = "";
  const row = (id, sub) => `<div class="item${S.sel[kind] === id ? " on" : ""}" data-id="${esc(id)}"><span>${esc(id)}${mark(kind, id)}</span><small>${esc(sub)}</small></div>`;
  if (kind === "topics") {
    const groups = {};
    rows.forEach(([id, t]) => (groups[t.category || "?"] ||= []).push([id, t]));
    for (const g of Object.keys(groups).sort()) {
      html += `<div class="group">${esc(g)}</div>` + groups[g].map(([id, t]) => row(id, `s${t.sensitivity ?? 0}`)).join("");
    }
  } else if (kind === "patterns") {
    const groups = {};
    rows.forEach(([id, p]) => (groups[p.intention || "?"] ||= []).push([id, p]));
    for (const g of Object.keys(groups).sort()) {
      html += `<div class="group">${esc(g)}</div>` + groups[g].map(([id, p]) => row(id, p.act)).join("");
    }
  } else if (kind === "intentions") {
    html = rows.map(([id, it]) => row(id, `${S.usage.patterns_per_intention?.[id] ?? 0} pat · d${it.depth}`)).join("");
  } else {
    html = rows.map(([id]) => row(id, `${(S.usage.intentions_per_move?.[id] || []).length} use`)).join("");
  }
  box.innerHTML = html || `<div class="hint" style="padding:12px">nothing matches</div>`;
  $$(".item", box).forEach(el => el.addEventListener("click", () => open(kind, el.dataset.id)));
}
$$("[data-filter]").forEach(inp => inp.addEventListener("input", () => { S.filter[inp.dataset.filter] = inp.value; renderList(inp.dataset.filter); }));
$$("[data-new]").forEach(b => b.addEventListener("click", () => newObject(b.dataset.new)));

// ── forms ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
const SENS = ["0 · anyone", "1 · acquaintances", "2 · friends", "3 · only the closest"];
const BLANK = {
  intentions: { label: "", wants: "", acts: { smalltalk: 2 }, moves: [], topics: [], depth: 1, half_life_hours: 24 },
  topics: { category: "", label: "", types: { smalltalk: 2 }, subject: "", keywords: [], sensitivity: 0, min_age: 0,
            drawn_to: {}, cooldown_hours: 24 },
  patterns: { intention: "catch_up", act: "inquiry", topics: ["*"], tones: ["casual"], examples: [""] },
  moves: "",
};

function newObject(kind) {
  const id = prompt(`Id of the new ${kind.slice(0, -1)}:`, kind === "topics" ? "category.name" : "");
  if (!id) return;
  if (items(kind).some(([k]) => k === id)) { toast(`${id} already exists`, true); return; }
  renderForm(kind, id, structuredClone(BLANK[kind]), true);
  S.sel[kind] = id;
}

function current(kind, id) {
  if (kind === "patterns") return S.data.patterns.find(p => p.id === id);
  return S.data[kind][id];
}

function field(label, inner, hint = "") {
  return `<div class="field"><label>${label}</label><div>${inner}${hint ? `<div class="hint">${hint}</div>` : ""}</div></div>`;
}

function weightsEditor(name, obj, options) {
  const rows = Object.entries(obj || {}).map(([k, v]) => weightRow(k, v, options)).join("");
  return `<div class="weights" data-weights="${name}">${rows}</div>
    <div class="row" style="margin-top:4px"><button class="btn" data-addweight="${name}">+ add</button></div>`;
}

function weightRow(k, v, options) {
  return `<div class="w"><select>${options.map(o => `<option${o === k ? " selected" : ""}>${esc(o)}</option>`).join("")}
    ${options.includes(k) ? "" : `<option selected>${esc(k)}</option>`}</select>
    <input type="number" step="0.5" min="0" value="${v}"><button class="btn danger" title="remove">×</button></div>`;
}

function checks(name, all, chosen, labels = {}) {
  return `<div class="checkgrid" data-checks="${name}">${all.map(o => `<label title="${esc(labels[o] || "")}">
    <input type="checkbox" value="${esc(o)}"${chosen.includes(o) ? " checked" : ""}> ${esc(o)}</label>`).join("")}</div>`;
}

function usedBy(kind, id) {
  const u = S.usage, d = S.data, link = (k, x) => `<a data-open="${k}|${esc(x)}">${esc(x)}</a>`;
  if (kind === "topics") {
    const ints = u.intentions_per_topic?.[id] || [];
    const pats = d.patterns.filter(p => (p.topics || []).includes(id)).map(p => p.id);
    return `Intentions: ${ints.map(x => link("intentions", x)).join("") || "none"}<br>Patterns: ${pats.map(x => link("patterns", x)).join("") || "none (only the “*” ones)"}`;
  }
  if (kind === "intentions") {
    const pats = d.patterns.filter(p => p.intention === id).map(p => p.id);
    return `Opener patterns: ${pats.map(x => link("patterns", x)).join("") || "none"}`;
  }
  if (kind === "moves") return `Intentions: ${(u.intentions_per_move?.[id] || []).map(x => link("intentions", x)).join("") || "none"}`;
  return "";
}

function renderForm(kind, id, draft, isNew = false) {
  const box = $(`[data-form="${kind}"]`);
  const o = draft ?? structuredClone(current(kind, id));
  if (o === undefined || o === null) { box.innerHTML = `<p class="hint">Pick one on the left.</p>`; return; }
  const C = S.catalogue, acts = C.acts.map(a => a.id);
  let body = "";
  if (kind === "intentions") {
    body += field("Label", `<input data-k="label" value="${esc(o.label)}">`);
    body += field("Wants", `<input data-k="wants" value="${esc(o.wants)}">`, "What the character wants from the conversation -- the prompts say “What you want from X: …”.");
    body += field("Acts", weightsEditor("acts", o.acts, acts), "Conversation acts it leans toward, and how strongly.");
    body += field("Moves", checks("moves", Object.keys(S.data.moves), o.moves || [], S.data.moves), "The moves its speaker leans toward; the script writer gets a shortlist.");
    body += field("Topics", checks("topics", Object.keys(S.data.topics).sort(), o.topics || []), "Topics it draws toward.");
    body += field("Depth", `<select data-k="depth" data-num>${[1, 2, 3].map(d => `<option value="${d}"${o.depth === d ? " selected" : ""}>${d} · ${esc(C.depth_words[d] || "")}</option>`).join("")}</select>`);
    body += field("Half-life (h)", `<input type="number" data-k="half_life_hours" data-num min="1" value="${o.half_life_hours ?? 24}">`, "How fast it fades if not acted on.");
    body += field("Min age", `<input type="number" data-k="min_age" data-num min="0" value="${o.min_age ?? ""}" placeholder="none">`);
  } else if (kind === "topics") {
    const cats = [...new Set(Object.values(S.data.topics).map(t => t.category))].sort();
    const typeOptions = [...acts, ...Object.keys(C.type_aliases)];
    body += field("Label", `<input data-k="label" value="${esc(o.label)}">`);
    body += field("Category", `<input data-k="category" list="cats" value="${esc(o.category)}"><datalist id="cats">${cats.map(c => `<option>${esc(c)}</option>`).join("")}</datalist>`);
    body += field("Conversation types", weightsEditor("types", o.types, typeOptions), "Which kinds of conversation it suits, and how well.");
    body += field("Subject", `<input data-k="subject" list="resolvers" value="${esc(o.subject)}"><datalist id="resolvers">${C.resolvers.map(r => `<option>${esc(r)}</option>`).join("")}</datalist>`,
                  "A resolver finds a real subject from the sim (their chores, a shared hobby, the grievance between them…). Without one it takes the pool, then memories tagged with this topic.");
    body += field("Pool", `<textarea data-k="pool" data-lines rows="3">${esc((o.pool || []).join("\n"))}</textarea>`, "Generic subjects, one per line, when nothing real comes up.");
    body += field("Keywords", `<input data-k="keywords" data-csv value="${esc((o.keywords || []).join(", "))}">`, "Memories with these words are tagged with this topic.");
    body += field("Sensitivity", `<select data-k="sensitivity" data-num>${SENS.map((s, i) => `<option value="${i}"${(o.sensitivity ?? 0) === i ? " selected" : ""}>${s}</option>`).join("")}</select>`, "How close they must be to talk about it.");
    body += field("Min age", `<input type="number" data-k="min_age" data-num min="0" value="${o.min_age ?? 0}">`);
    body += field("Cooldown (h)", `<input type="number" data-k="cooldown_hours" data-num min="0" value="${o.cooldown_hours ?? 24}">`, "A pair won't come back to it sooner.");
    body += field("Drawn to: hobbies", `<input data-k="drawn_to.hobbies" data-csv value="${esc((o.drawn_to?.hobbies || []).join(", "))}">`);
    body += field("Drawn to: traits", `<input data-k="drawn_to.traits" data-csv value="${esc((o.drawn_to?.traits || []).join(", "))}">`, "People with these like bringing it up.");
  } else if (kind === "patterns") {
    const W = o.when || {};
    body += field("Intention", `<select data-k="intention">${Object.keys(S.data.intentions).sort().map(i => `<option${o.intention === i ? " selected" : ""}>${esc(i)}</option>`).join("")}</select>`);
    body += field("Act", `<select data-k="act">${acts.map(a => `<option${o.act === a ? " selected" : ""}>${esc(a)}</option>`).join("")}</select>`);
    body += field("Topics", `<label class="row" style="color:var(--text);padding:0 0 4px"><input type="checkbox" id="anyTopic" style="width:auto"${(o.topics || []).includes("*") ? " checked" : ""}> any topic (*)</label>` +
                  checks("topics", Object.keys(S.data.topics).sort(), (o.topics || []).filter(t => t !== "*")));
    body += field("Tones", `<input data-k="tones" data-csv value="${esc((o.tones || []).join(", "))}">`);
    body += field("Examples", `<textarea data-k="examples" data-lines rows="4" id="examples">${esc((o.examples || []).join("\n"))}</textarea>
      <div class="vars">${C.variables.map(v => `<button type="button" data-var="${v}">{${v}}</button>`).join("")}</div>
      <div class="preview" id="preview"></div>`, "One per line. Never said word for word: they're seeds the AI rephrases. A line with a variable that can't be filled is dropped.");
    body += field("Keywords", `<input data-k="keywords" data-csv value="${esc((o.keywords || []).join(", "))}">`, "For {recall}: a memory with these words (else by the topic's tag).");
    const bools = ["has_subject", "has_event", "has_recall", "has_recall_long", "has_recall_shared", "has_hobby", "has_thread", "partner"];
    body += field("Only when", `<div class="checkgrid" data-when>${bools.map(k => `<label title="${esc(C.when_keys[k])}"><input type="checkbox" value="${k}"${W[k] ? " checked" : ""}> ${k.replace(/^has_/, "")}</label>`).join("")}</div>
      <div class="kv" style="margin-top:8px;align-items:center">
        <span>thread state</span>${checks("thread_state", C.thread_states, W.thread_state || [])}
        <span>listener younger than</span><input type="number" data-when-num="listener_age_max" value="${W.listener_age_max ?? ""}">
        <span>speaker at least</span><input type="number" data-when-num="speaker_age_min" value="${W.speaker_age_min ?? ""}">
        <span>speaker younger than</span><input type="number" data-when-num="speaker_age_max" value="${W.speaker_age_max ?? ""}">
        <span>listener has field</span><input data-when-str="listener_has" value="${esc(W.listener_has ?? "")}">
      </div>`);
  } else if (kind === "moves") {
    body += field("Description", `<input data-k="description" value="${esc(typeof o === "string" ? o : o.description)}">`, "The script writer sees it in the list of moves.");
  }
  const probs = isNew ? [] : probsFor(kind, id);
  box.innerHTML = `<h2>${isNew ? "New " + kind.slice(0, -1) + ": " : ""}<span id="formId">${esc(id)}</span></h2>
    ${field("Id", `<input id="idInput" value="${esc(id)}">`, isNew ? "" : "Change it to rename: everything that refers to it follows.")}
    ${body}
    <div class="row" style="margin:14px 0">
      <button class="btn primary" id="saveBtn">${isNew ? "Create" : "Save"}</button>
      ${isNew ? "" : `<button class="btn" id="dupBtn">Duplicate</button><button class="btn danger" id="delBtn">Delete</button>`}
      <button class="btn" id="revertBtn">Revert</button>
    </div>
    ${isNew ? "" : `<div class="used">${usedBy(kind, id)}</div>`}
    <div class="problems" id="formProbs">${probList(probs)}</div>`;
  wireForm(kind, id, isNew, box);
}

function probList(probs) {
  return probs.map(p => `<div class="prob ${p.level}"><code>${esc(p.where)}</code> ${esc(p.text)}</div>`).join("");
}

function wireForm(kind, id, isNew, box) {
  $$("[data-open]", box).forEach(a => a.addEventListener("click", () => { const [k, x] = a.dataset.open.split("|"); open(k, x); }));
  $$("[data-addweight]", box).forEach(b => b.addEventListener("click", () => {
    const name = b.dataset.addweight;
    const opts = name === "acts" ? S.catalogue.acts.map(a => a.id) : [...S.catalogue.acts.map(a => a.id), ...Object.keys(S.catalogue.type_aliases)];
    $(`[data-weights="${name}"]`, box).insertAdjacentHTML("beforeend", weightRow(opts[0], 1, opts));
    wireWeightRemove(box);
  }));
  wireWeightRemove(box);
  $("#saveBtn", box).addEventListener("click", () => saveForm(kind, id, isNew, box));
  $("#revertBtn", box).addEventListener("click", () => isNew ? (box.innerHTML = "") : renderForm(kind, id));
  $("#delBtn", box)?.addEventListener("click", () => del(kind, id));
  $("#dupBtn", box)?.addEventListener("click", () => {
    const nid = prompt("Id of the copy:", id + "_copy");
    if (nid) renderForm(kind, nid, readForm(kind, box), true);
  });
  if (kind === "patterns") {
    const ta = $("#examples", box);
    $$("[data-var]", box).forEach(b => b.addEventListener("click", () => {
      const v = `{${b.dataset.var}}`, s = ta.selectionStart ?? ta.value.length;
      ta.value = ta.value.slice(0, s) + v + ta.value.slice(ta.selectionEnd ?? s);
      ta.focus(); ta.selectionStart = ta.selectionEnd = s + v.length;
      preview(box);
    }));
    ta.addEventListener("input", () => preview(box));
    preview(box);
  }
}

function wireWeightRemove(box) {
  $$(".weights .w button", box).forEach(b => { b.onclick = () => b.closest(".w").remove(); });
}

const SAMPLE = { name: "Robert Hayes", first: "Robert", address: "Robert", time_of_day: "evening", weekday: "Tuesday",
                 weather: "rain", place: "the kitchen", subject: "the dishes", event: "Saturday's match", when: "on Saturday",
                 hobby: "gardening", job: "the hospital", school: "Maple High", recall: "the burnt lasagna last week",
                 recall_long: "that summer at the lake", recall_shared: "the trip to the coast", last_talk: "yesterday",
                 thread: "your promotion" };

function preview(box) {
  const lines = $("#examples", box).value.split("\n").filter(l => l.trim());
  const known = new Set(S.catalogue.variables);
  $("#preview", box).innerHTML = lines.map(l => {
    const bad = [...l.matchAll(/\{([a-z_]+)\}/g)].map(m => m[1]).filter(v => !known.has(v));
    const filled = l.replace(/\{([a-z_]+)\}/g, (m, v) => SAMPLE[v] ?? m);
    return `<div${bad.length ? ' style="color:var(--bad)"' : ""}>${esc(filled)}${bad.length ? ` -- unknown: ${esc(bad.join(", "))}` : ""}</div>`;
  }).join("");
}

function readForm(kind, box) {
  if (kind === "moves") return { description: $('[data-k="description"]', box).value.trim() };
  const o = structuredClone(current(kind, S.sel[kind]) || BLANK[kind]);
  $$("[data-k]", box).forEach(el => {
    let v = el.value;
    if (el.hasAttribute("data-num")) v = v === "" ? undefined : Number(v);
    else if (el.hasAttribute("data-csv")) v = v.split(",").map(x => x.trim()).filter(Boolean);
    else if (el.hasAttribute("data-lines")) v = v.split("\n").map(x => x.trim()).filter(Boolean);
    else v = v.trim();
    const path = el.dataset.k.split(".");
    let tgt = o;
    for (const p of path.slice(0, -1)) tgt = (tgt[p] ||= {});
    const last = path[path.length - 1];
    if (v === undefined || (Array.isArray(v) && !v.length && ["pool", "keywords", "hobbies", "traits"].includes(last))) delete tgt[last];
    else tgt[last] = v;
  });
  $$("[data-weights]", box).forEach(w => {
    const out = {};
    $$(".w", w).forEach(r => { const k = $("select", r).value, n = Number($("input", r).value); if (k && n > 0) out[k] = n; });
    o[w.dataset.weights] = out;
  });
  $$("[data-checks]", box).forEach(c => {
    if (c.dataset.checks === "thread_state") return;
    o[c.dataset.checks] = $$("input:checked", c).map(i => i.value);
  });
  if (kind === "topics" && o.drawn_to) for (const k of Object.keys(o.drawn_to)) if (!o.drawn_to[k]?.length) delete o.drawn_to[k];
  if (kind === "patterns") {
    if ($("#anyTopic", box).checked) o.topics = ["*", ...o.topics];
    if (!o.topics.length) o.topics = ["*"];
    const when = {};
    $$("[data-when] input:checked", box).forEach(i => { when[i.value] = true; });
    const ts = $$('[data-checks="thread_state"] input:checked', box).map(i => i.value);
    if (ts.length) when.thread_state = ts;
    $$("[data-when-num]", box).forEach(i => { if (i.value !== "") when[i.dataset.whenNum] = Number(i.value); });
    $$("[data-when-str]", box).forEach(i => { if (i.value.trim()) when[i.dataset.whenStr] = i.value.trim(); });
    if (Object.keys(when).length) o.when = when; else delete o.when;
    delete o.id;
  }
  return o;
}

async function saveForm(kind, id, isNew, box) {
  const newId = $("#idInput", box).value.trim();
  if (!newId) { toast("the id can't be empty", true); return; }
  const obj = readForm(kind, box);
  const rename = !isNew && newId !== id ? `?rename_from=${encodeURIComponent(id)}` : "";
  try {
    const j = await api("PUT", `/${kind}/${encodeURIComponent(newId)}${rename}`, obj);
    toast(rename ? `renamed ${id} → ${newId}` : j.created ? `created ${newId}` : `saved ${newId}`);
    S.sel[kind] = newId;
    await reload();
    renderForm(kind, newId);
  } catch (e) {
    toast(e.message, true);
    $("#formProbs", box).innerHTML = probList(e.problems || []);
  }
}

async function del(kind, id) {
  if (!confirm(`Delete ${kind.slice(0, -1)} “${id}”? This can't be undone.`)) return;
  try {
    await api("DELETE", `/${kind}/${encodeURIComponent(id)}`);
    toast(`deleted ${id}`);
    S.sel[kind] = null;
    await reload();
    $(`[data-form="${kind}"]`).innerHTML = `<p class="hint">Deleted.</p>`;
  } catch (e) {
    toast(e.message, true);
    $("#formProbs", $(`[data-form="${kind}"]`)).innerHTML = probList(e.problems || []);
  }
}

// ── overview ──────────────────────────────────────────────────────────────────────────────────────────────────────────
function renderOverview() {
  const d = S.data, u = S.usage;
  const errs = S.problems.filter(p => p.level === "error"), warns = S.problems.filter(p => p.level !== "error");
  const probRows = (list) => list.map(p => { const [k, id] = p.where.split(":");
    return `<div class="prob ${p.level}"><a data-open="${k}|${esc(id)}" style="color:var(--accent);cursor:pointer"><code>${esc(p.where)}</code></a> ${esc(p.text)}</div>`; }).join("");
  const intentRows = Object.entries(d.intentions).sort().map(([id, it]) => `<tr>
      <td><a data-open="intentions|${esc(id)}" style="color:var(--accent);cursor:pointer">${esc(id)}</a></td>
      <td>${esc(it.wants)}</td>
      <td>${Object.entries(it.acts || {}).map(([a, w]) => `<span class="pill">${esc(a)} ${w}</span>`).join(" ")}</td>
      <td>${(it.moves || []).map(m => `<span class="pill">${esc(m)}</span>`).join(" ")}</td>
      <td class="num">${it.depth}</td><td class="num">${it.half_life_hours}h</td>
      <td class="num">${u.patterns_per_intention?.[id] ?? 0}</td></tr>`).join("");
  const cats = {};
  Object.entries(d.topics).forEach(([id, t]) => (cats[t.category] ||= []).push(id));
  $("#overview").innerHTML = `
    <p class="hint">${esc(S.docs.intentions || "")}</p>
    <div class="row" style="gap:18px;margin:8px 0 4px">
      <span><b>${Object.keys(d.intentions).length}</b> intentions</span><span><b>${Object.keys(d.topics).length}</b> topics in ${Object.keys(cats).length} categories</span>
      <span><b>${d.patterns.length}</b> opener patterns</span><span><b>${Object.keys(d.moves).length}</b> moves</span>
    </div>
    ${errs.length ? `<h3>Errors</h3>${probRows(errs)}` : ""}
    ${warns.length ? `<h3>Warnings</h3>${probRows(warns)}` : ""}
    <h3>Intentions</h3>
    <table><tr><th>Intention</th><th>Wants</th><th>Acts</th><th>Moves</th><th>Depth</th><th>Half-life</th><th>Patterns</th></tr>${intentRows}</table>
    <h3>Topics</h3>
    <table><tr><th>Category</th><th>Topics</th></tr>${Object.keys(cats).sort().map(c => `<tr><td>${esc(c)}</td><td>${cats[c].sort().map(t =>
      `<a data-open="topics|${esc(t)}" style="color:var(--accent);cursor:pointer;margin-right:10px">${esc(t.split(".").slice(1).join(".") || t)}</a>`).join("")}</td></tr>`).join("")}</table>`;
  $$("#overview [data-open]").forEach(a => a.addEventListener("click", () => { const [k, x] = a.dataset.open.split("|"); open(k, x); }));
}

// ── live ──────────────────────────────────────────────────────────────────────────────────────────────────────────────
async function loadLive() {
  $("#live").innerHTML = `<p class="hint">loading…</p>`;
  try { S.live = await api("GET", "/live"); } catch (e) { $("#live").innerHTML = `<p class="prob">${esc(e.message)}</p>`; return; }
  renderLive();
}

function renderLive() {
  const L = S.live;
  const chars = L.characters.filter(c => c.intentions.length);
  const intentRows = chars.map(c => c.intentions.map((i, n) => `<tr>
      ${n === 0 ? `<td rowspan="${c.intentions.length}"><b>${esc(c.name)}</b> <span class="hint">${c.age ?? ""}</span></td>` : ""}
      <td class="num">${i.priority ?? ""}</td>
      <td><a data-open="intentions|${esc(i.intention)}" style="color:var(--accent);cursor:pointer">${esc(i.intention)}</a></td>
      <td>${esc(i.target_name || i.target_id || "")}</td>
      <td><span class="bar" style="width:${Math.round(60 * (i.strength || 0))}px"></span> <span class="hint">${(i.strength || 0).toFixed(2)}</span></td>
      <td>${esc(i.reason || "")}${i.subject ? ` <span class="hint">— ${esc(i.subject)}</span>` : ""}</td></tr>`).join("")).join("");
  const threadRows = L.threads.map(t => `<tr><td>${esc(t.pair.join(" & "))}</td><td>${esc(t.subject)}</td>
      <td>${esc(t.whose_name || "both")}</td><td><span class="pill ${t.state}">${esc(t.state.replace("_", " "))}</span></td>
      <td class="num">${(t.weight ?? 0).toFixed(2)}</td>
      <td>${t.open_question ? esc(t.open_question.question) : ""}${t.news ? ` <span class="hint">news: ${esc(t.news)}</span>` : ""}</td></tr>`).join("");
  const convCards = L.conversations.map(c => {
    const p = c.plan || {};
    const side = (s) => s ? `${esc(s.intention || "")}${s.default ? " (default)" : ""}` : "";
    return `<div class="card"><h4>${esc(c.names.join(" & "))} <span class="hint">${esc(c.subject || "")}</span></h4>
      <div class="kv">
        <span>intentions</span><span>${side(p.speaker)} → ${side(p.listener)}</span>
        <span>topic</span><span>${esc(p.topic?.label || p.topic?.id || "")}${p.topic?.subject ? " — " + esc(p.topic.subject) : ""}</span>
        <span>depth</span><span>aimed ${(typeof p.depth === "object" ? p.depth?.target : p.depth) ?? "?"}${c.depth_reached ? `, reached ${c.depth_reached}` : ""}</span>
        <span>moves said</span><span>${(p.moves_used || []).filter(m => m.move).map(m => `<span class="pill">${esc(m.move)}</span>`).join(" ") || "–"}</span>
        <span>what it changed</span><span>${(c.consequences || []).map(x => esc(x.what)).join("; ") || "–"}</span>
      </div></div>`;
  }).join("");
  $("#live").innerHTML = `
    <div class="toolbar"><button class="btn" id="liveRefresh">Refresh</button><span class="hint">A snapshot of the world${moment(L.tick) ? ` on ${moment(L.tick)}` : ""} -- it doesn't update by itself.</span></div>
    <h3>What they want from whom</h3>
    ${chars.length ? `<table><tr><th>Character</th><th>#</th><th>Intention</th><th>Toward</th><th>Strength</th><th>Why</th></tr>${intentRows}</table>` : `<p class="hint">Nobody has an intention right now.</p>`}
    <h3>Threads</h3>
    ${L.threads.length ? `<table><tr><th>Pair</th><th>Subject</th><th>Whose</th><th>State</th><th>Weight</th><th>Open question / news</th></tr>${threadRows}</table>` : `<p class="hint">No threads yet: they appear as conversations are read.</p>`}
    <h3>Recent conversations</h3>
    ${convCards || `<p class="hint">No planned conversations archived yet.</p>`}`;
  $("#liveRefresh").addEventListener("click", loadLive);
  $$("#live [data-open]").forEach(a => a.addEventListener("click", () => { const [k, x] = a.dataset.open.split("|"); open(k, x); }));
}

// ── try a pair ────────────────────────────────────────────────────────────────────────────────────────────────────────
async function renderTry() {
  const box = $("#try");
  if (!S.live) { box.innerHTML = `<p class="hint">loading characters…</p>`; try { S.live = await api("GET", "/live"); } catch (e) { box.innerHTML = `<p class="prob">${esc(e.message)}</p>`; return; } }
  if ($("#tryA")) return;
  const opts = [...S.live.characters].sort((a, b) => a.name.localeCompare(b.name)).map(c => `<option value="${esc(c.id)}">${esc(c.name)}</option>`).join("");
  box.innerHTML = `<div class="toolbar">
      <select id="tryA">${opts}</select><span>talks to</span><select id="tryB">${opts}</select>
      <select id="tryMedium"><option value="in_person">in person</option><option value="call">on the phone</option></select>
      <button class="btn primary" id="tryGo">Try</button>
      <span class="hint">What a conversation between them would be about right now. Worked out on a copy of the world -- nothing changes.</span>
    </div><div id="tryOut"></div>`;
  if (S.live.characters.length > 1) $("#tryB").selectedIndex = 1;
  $("#tryGo").addEventListener("click", tryPair);
}

async function tryPair() {
  const out = $("#tryOut");
  out.innerHTML = `<p class="hint">thinking…</p>`;
  let r;
  try { r = await api("POST", "/try", { a: $("#tryA").value, b: $("#tryB").value, medium: $("#tryMedium").value }); }
  catch (e) { out.innerHTML = `<p class="prob">${esc(e.message)}</p>`; return; }
  const want = (w) => w ? `<a data-open="intentions|${esc(w.intention)}" style="color:var(--accent);cursor:pointer">${esc(w.intention)}</a>${w.default ? " (default)" : ""}${w.reason ? ` — ${esc(w.reason)}` : ""}${w.subject ? ` <span class="hint">(${esc(w.subject)})</span>` : ""}` : "–";
  const br = r.brief || {}, act = r.act || {};
  const plan = (p, who) => !p ? "" : `<div class="card"><h4>${esc(who)}</h4><div class="kv">
      <span>wants</span><span>${esc(p.wants || "")}</span>
      <span>leans toward</span><span>${(p.moves || []).map(m => `<span class="pill">${esc(m)}</span>`).join(" ")}${p.avoid?.length ? ` <span class="hint">less likely: ${esc(p.avoid.join(", "))}</span>` : ""}</span>
      <span>keeps to themselves</span><span>${esc((p.wont_mention || []).join("; ")) || "–"}</span>
      <span>sticks to the story</span><span>${esc((p.cover || []).join("; ")) || "–"}</span>
      <span>might confide</span><span>${esc(p.might_confide || "–")}</span>
      <span>may be reminded of</span><span>${p.reminded_of ? esc(`${p.reminded_of.text}${p.reminded_of.person ? " (" + p.reminded_of.person + ")" : ""} — ${p.reminded_of.move}`) : "–"}</span>
    </div></div>`;
  out.innerHTML = `
    <div class="card"><h4>${esc(r.a)} → ${esc(r.b)}</h4><div class="kv">
      <span>${esc(r.a)} wants</span><span>${want(r.a_wants)}</span>
      <span>${esc(r.b)} wants</span><span>${want(r.b_wants)}</span>
      <span>act</span><span>${esc(act.act || "–")}${act.pattern ? ` · pattern <a data-open="patterns|${esc(act.pattern)}" style="color:var(--accent);cursor:pointer">${esc(act.pattern)}</a>` : ""}${r.act_error ? ` <span style="color:var(--bad)">${esc(r.act_error)}</span>` : ""}</span>
      <span>topic</span><span>${esc(br.topic?.label || act.topic_id || "–")}${(br.topic?.subject || act.subject) ? " — " + esc(br.topic?.subject || act.subject) : ""}</span>
      <span>opener seeds</span><span class="seeds">${(act.seeds || []).map(s => `<div>“${esc(s)}”</div>`).join("") || "–"}</span>
      <span>depth</span><span>${br.depth ?? "–"}${br.depth ? ` · ${esc(S.catalogue.depth_words[br.depth] || "")}` : ""}</span>
      <span>threads</span><span>${esc((br.threads || []).join("; ")) || "–"}</span>
      ${r.brief_error ? `<span>error</span><span style="color:var(--bad)">${esc(r.brief_error)}</span>` : ""}
    </div></div>
    ${plan(br.a_plan, r.a)}${plan(br.b_plan, r.b)}
    <h3>Topic candidates for ${esc(r.a)}</h3>
    <table><tr><th>Topic</th><th>Subject</th><th>Weight</th><th>From</th></tr>${(r.topics || []).map(t => `<tr>
      <td><a data-open="topics|${esc(t.topic)}" style="color:var(--accent);cursor:pointer">${esc(t.label || t.topic)}</a></td>
      <td>${esc(t.subject || "")}</td><td class="num">${(t.weight ?? 0).toFixed(2)}</td>
      <td>${t.thread_id ? `<span class="pill ${esc(t.thread_state)}">thread · ${esc(t.thread_state)}</span>` : esc(t.source || "")}</td></tr>`).join("")}</table>`;
  $$("#tryOut [data-open]").forEach(a => a.addEventListener("click", () => { const [k, x] = a.dataset.open.split("|"); open(k, x); }));
}

// ── start ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
(async () => {
  try { await reload(); }
  catch (e) { $("#overview").innerHTML = `<p class="prob">Couldn't load the registries: ${esc(e.message)}</p>`; return; }
  const [tab, id] = (location.hash.slice(1) || "overview").split("/");
  if (id && ["intentions", "topics", "patterns", "moves"].includes(tab)) open(tab, decodeURIComponent(id));
  else showTab(tab || "overview");
})();
