// src/reviewTab.js -- the inspector's Review tab: what is in a character's mind, why it's there, and your verdict on it
// (backend: systems/mind_review.py, api/mind_review.py).
//
//   Intentions   what they want to do, strongest first
//   Topics       what they want to talk about, and with whom
//   Memories     newest first (event-log entries left out unless asked for)
//   Verdicts     what you decided before (undo), and what is being kept away from them
//   Bugs         every "broken logic" verdict, everyone's, with the code it came from
//
// Each has "Why" (what raised it, how it was weighed, the memories behind it) and 👍 / 👎. 👎 takes it out of their mind and
// keeps something like it away; the note, the better option and the order you'd rather have are what they learn from.
//
// Loaded when the tab opens, on another character, after a verdict and on Refresh -- not on every world update, which
// would wipe what is being typed.

const STYLE = `
.review { font-size: 12px; line-height: 1.45; }
.review .hint { opacity: .65; font-size: 11px; margin: 4px 0; }
.review button { font: inherit; color: inherit; background: rgba(255,255,255,.08); border: 1px solid rgba(255,255,255,.14); border-radius: 6px; padding: 5px 9px; cursor: pointer; }
.review button:hover { background: rgba(255,255,255,.16); }
.review button:focus-visible, .review input:focus-visible, .review textarea:focus-visible, .review select:focus-visible { outline: 2px solid #58a6ff; outline-offset: 1px; }
.review button.on { background: #1f6feb; border-color: #1f6feb; color: #fff; }
.review button.go { background: #1f6feb; border-color: #1f6feb; color: #fff; }
.review button:disabled { opacity: .45; cursor: default; }
.review .row { display: flex; flex-wrap: wrap; gap: 5px; align-items: center; }
.review .secs { position: sticky; top: 0; z-index: 2; padding: 6px 0; background: var(--panel-bg, rgba(16,18,24,.97)); }
.review .item { border-bottom: 1px solid rgba(255,255,255,.1); padding: 8px 0; }
.review .top { display: flex; gap: 6px; align-items: flex-start; }
.review .top .label { flex: 1; min-width: 0; overflow-wrap: anywhere; }
.review .score { opacity: .6; font-variant-numeric: tabular-nums; }
.review .sub { opacity: .6; font-size: 11px; }
.review dl.why { margin: 6px 0 0; display: grid; grid-template-columns: max-content 1fr; gap: 2px 8px; font-size: 11px; }
.review dl.why dt { opacity: .6; max-width: 110px; }
.review dl.why dd { margin: 0; overflow-wrap: anywhere; }
.review .form { margin-top: 8px; padding: 8px; background: rgba(255,255,255,.05); border-radius: 8px; display: grid; gap: 8px; }
.review .form label { display: block; opacity: .75; margin-bottom: 3px; }
.review textarea, .review input[type=text], .review select { width: 100%; box-sizing: border-box; font: inherit; color: inherit; background: rgba(0,0,0,.3); border: 1px solid rgba(255,255,255,.2); border-radius: 6px; padding: 5px 7px; }
.review select option { color: #111; }
.review ol.rank { list-style: none; margin: 0; padding: 0; display: grid; gap: 3px; }
.review ol.rank li { display: flex; gap: 5px; align-items: center; background: rgba(255,255,255,.05); border-radius: 6px; padding: 2px 4px 2px 8px; }
.review ol.rank li.this { outline: 1px solid #58a6ff; }
.review ol.rank li span { flex: 1; min-width: 0; overflow-wrap: anywhere; }
.review .err { color: #f85149; }
.review .good { color: #3fb950; } .review .bad { color: #f85149; }
.review .undone { opacity: .5; }
`;

const RANKED = 8;
const SECTIONS = [["intentions", "Intentions"], ["topics", "Topics"], ["memories", "Memories"], ["verdicts", "Verdicts"], ["bugs", "Bugs"]];
const KIND = { intentions: "intention", topics: "topic", memories: "memory" };
const EMPTY = { intentions: "They want nothing in particular right now.", topics: "There's no one they want to talk to about anything right now.",
  memories: "No memories to show." };

const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[ch]));
const when = (tick) => (tick != null && window._simDateTimeAt ? window._simDateTimeAt(tick) : "");

let S = { charId: null, el: null, data: null, bugs: null, section: "intentions", open: new Set(), form: null, error: null, busy: false, debug: false, n: 60 };

function ensureCss() {
  if (document.getElementById("reviewTabCss")) return;
  const st = document.createElement("style");
  st.id = "reviewTabCss";
  st.textContent = STYLE;
  document.head.appendChild(st);
}

async function call(path, body) {
  const r = await fetch(`/admin/mind/${path}`, body === undefined ? undefined
    : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  let j = null;
  try { j = await r.json(); } catch { /* not JSON: the status says enough */ }
  if (!r.ok || !j) throw new Error((j && j.detail && String(j.detail)) || `the simulation answered ${r.status}`);
  return j;
}

const whyRows = (why) => `<dl class="why">${(why || []).map((w) =>
  `<dt>${esc(w.k)}</dt><dd>${esc(w.v)}${w.tick != null && when(w.tick) ? ` <span class="sub">${esc(when(w.tick))}</span>` : ""}</dd>`).join("") || "<dt></dt><dd>Nothing recorded.</dd>"}</dl>`;

function openForm(key, verdict) {
  const kind = KIND[S.section];
  const item = S.data[S.section].find((x) => x.key === key);
  if (!item) return;
  let opts = [];
  if (kind === "intention") opts = S.data.intentions.map((x) => ({ key: x.key, label: x.label }));
  if (kind === "topic") opts = item.options.filter((o) => !o.new).map((o) => ({ key: o.key, label: o.label }));
  let shown = opts.slice(0, RANKED);
  const self = opts.find((o) => o.key === key);
  if (self && !shown.includes(self)) shown = [...shown.slice(0, RANKED - 1), self];
  S.form = { kind, key, verdict, reason: null, comment: "", better: "", rank: shown, moved: false, scope: "similar", tag: item.tags?.[0] || "", also: false };
  S.error = null;
}

function form(item) {
  const f = S.form, no = f.verdict === "disapprove";
  const part = [];
  if (no) part.push(`<div><label>What's wrong with it?</label><div class="row">${Object.entries(S.data.reasons).map(([id, t]) =>
    `<button data-reason="${id}" class="${f.reason === id ? "on" : ""}" aria-pressed="${f.reason === id}">${esc(t)}</button>`).join("")}</div>
    ${f.reason === "broken_logic" ? '<p class="hint">Goes on the bug list. The character learns nothing from it.</p>' : ""}</div>`);
  part.push(`<div><label for="rvComment">${no ? "Why? (optional)" : "What's good about it? (optional)"}</label>
    <textarea id="rvComment" data-f="comment" rows="2">${esc(f.comment)}</textarea></div>`);
  if (no && f.kind === "topic") part.push(`<div><label for="rvBetter">What should they talk about instead? (optional)</label>
    <select id="rvBetter" data-f="better"><option value="">Nothing in particular</option>${item.options.filter((o) => o.key !== f.key).map((o) =>
      `<option value="${esc(o.key)}" ${f.better === o.key ? "selected" : ""}>${esc(o.label)}</option>`).join("")}</select></div>`);
  else if (no) part.push(`<div><label for="rvBetter">${f.kind === "memory" ? "What should they remember instead? (optional)" : "What would fit them better? (optional)"}</label>
    <input id="rvBetter" type="text" data-f="better" value="${esc(f.better)}"></div>`);
  if (no && f.kind === "memory") {
    part.push(`<div><label>Keep away from now on</label><div class="row">
      ${[["one", "Just this one"], ["similar", "Ones like it"], ...(item.tags.length ? [["tag", "Everything tagged…"]] : [])].map(([id, t]) =>
        `<button data-scope="${id}" class="${f.scope === id ? "on" : ""}" aria-pressed="${f.scope === id}">${t}</button>`).join("")}</div>
      ${f.scope === "tag" ? `<select data-f="tag" aria-label="Tag" style="margin-top:5px">${item.tags.map((t) => `<option ${t === f.tag ? "selected" : ""}>${esc(t)}</option>`).join("")}</select>
        <p class="hint">Parts of the simulation look memories up by their tag. Choose this only when they shouldn't remember that kind of thing at all.</p>` : ""}
      ${f.scope !== "one" ? `<label class="row" style="margin-top:6px"><input type="checkbox" data-f="also" ${f.also ? "checked" : ""}>
        Also remove those they already have${f.scope === "similar" ? ` (${item.alike})` : ""}</label>` : ""}</div>`);
  }
  if (f.rank.length > 1) part.push(`<div><label>Put them in the order you'd prefer (optional)</label>
    <ol class="rank">${f.rank.map((o, i) => `<li class="${o.key === f.key ? "this" : ""}"><span>${i + 1}. ${esc(o.label)}</span>
      <button data-up="${i}" ${i ? "" : "disabled"} aria-label="Move ${esc(o.label)} up">▲</button>
      <button data-down="${i}" ${i < f.rank.length - 1 ? "" : "disabled"} aria-label="Move ${esc(o.label)} down">▼</button></li>`).join("")}</ol></div>`);
  part.push(`<div class="row"><button class="go" data-send ${S.busy ? "disabled" : ""}>${no ? "Remove it" : "Approve"}</button>
    <button data-cancel>Cancel</button><span class="err" role="alert">${esc(S.error || "")}</span></div>`);
  return `<div class="form">${part.join("")}</div>`;
}

function itemHtml(x) {
  const open = S.open.has(x.key), f = S.form && S.form.key === x.key && S.form.kind === KIND[S.section];
  const sub = S.section === "memories" ? [when(x.tick), ...(x.tags || []).slice(0, 3)].filter(Boolean).join(" · ")
    : x.comes_back ? "a real need: if removed, it comes back while it lasts" : "";
  return `<div class="item"><div class="top"><div class="label">${esc(x.label)}${sub ? `<div class="sub">${esc(sub)}</div>` : ""}</div>
    ${x.score != null ? `<span class="score" title="How strongly it counts right now">${esc(Math.round(x.score))}</span>` : ""}
    <button data-why="${esc(x.key)}" aria-expanded="${open}">Why</button>
    <button data-yes="${esc(x.key)}" aria-label="Approve" title="Approve">👍</button>
    <button data-no="${esc(x.key)}" aria-label="Disapprove" title="Disapprove">👎</button></div>
    ${open ? whyRows(x.why) : ""}${f ? form(x) : ""}</div>`;
}

function verdictHtml(r, whose = "") {
  const yes = r.verdict === "approve";
  const bits = [r.reason ? S.data.reasons[r.reason] : "", r.comment, r.better ? `Better: ${r.better}` : "",
    r.ranking?.length > 1 ? `Preferred order: ${r.ranking.join(" › ")}` : ""].filter(Boolean);
  const open = S.open.has(r.id);
  return `<div class="item ${r.undone ? "undone" : ""}"><div class="top"><div class="label"><span class="${yes ? "good" : "bad"}">${yes ? "Approved" : "Removed"}</span>
    ${esc(whose)}${esc(r.kind)}: ${esc(r.label)}${bits.length ? `<div>${bits.map(esc).join("<br>")}</div>` : ""}<div class="sub">${esc(when(r.tick))}${r.undone ? " · undone" : ""}</div></div>
    <button data-why="${esc(r.id)}" aria-expanded="${open}">Why</button>
    ${whose || r.undone ? "" : `<button data-undo="${esc(r.id)}" ${S.busy ? "disabled" : ""}>Undo</button>`}</div>${open ? whyRows(r.why) : ""}</div>`;
}

function verdicts() {
  const d = S.data;
  const held = d.blocks.map((b) => `<div class="item"><div class="top"><div class="label">${b.scope === "tag" ? `memories tagged ${esc(b.tag)}` : b.scope === "similar" ? "memories like" : esc(b.kind)}: ${esc(b.label)}
    <div class="sub">${b.hits ? `kept away ${b.hits} time${b.hits === 1 ? "" : "s"}` : "hasn't come up again"}${b.until ? ` · until ${esc(when(b.until) || "tomorrow")}` : " · until you undo it"}</div></div>
    <button data-undo="${esc(b.review_id)}" ${S.busy ? "disabled" : ""}>Allow again</button></div></div>`).join("");
  return `<h4>Being kept away</h4>${held || '<p class="hint">Nothing.</p>'}
    <h4>Your verdicts</h4>${d.reviews.map((r) => verdictHtml(r)).join("") || '<p class="hint">None yet.</p>'}
    <p class="hint"><a href="/admin/mind/export" target="_blank" rel="noopener" style="color:#58a6ff">Everything, as data</a></p>`;
}

function body() {
  if (S.section === "verdicts") return verdicts();
  if (S.section === "bugs") {
    if (!S.bugs) return '<p class="hint">Loading…</p>';
    return S.bugs.length ? S.bugs.map((r) => verdictHtml(r, `${r.name} -- `)).join("")
      : '<p class="hint">None reported. Mark something as "Broken logic" and it shows up here, for every character.</p>';
  }
  const list = S.data[S.section].map(itemHtml).join("") || `<p class="hint">${EMPTY[S.section]}</p>`;
  return S.section !== "memories" ? list : `<label class="row hint"><input type="checkbox" data-debug ${S.debug ? "checked" : ""}> Show event-log entries too</label>${list}
    ${S.data.memories.length >= S.n && S.n < 400 ? '<p><button data-more>Show more</button></p>' : ""}`;
}

function render() {
  const el = S.el;
  if (!el || !S.data) return;
  el.innerHTML = `<div class="review"><div class="secs row">${SECTIONS.map(([id, t]) =>
    `<button data-sec="${id}" class="${S.section === id ? "on" : ""}" aria-pressed="${S.section === id}">${t}</button>`).join("")}
    <button data-refresh ${S.busy ? "disabled" : ""}>Refresh</button></div>
    ${S.error && !S.form ? `<p class="err" role="alert">${esc(S.error)}</p>` : ""}${body()}</div>`;
}

async function load() {
  const id = S.charId;
  try {
    const d = await call(`${encodeURIComponent(id)}?memories=${S.n}&debug=${S.debug}`);
    if (S.charId !== id) return;                           // another character was selected meanwhile
    S.data = d;
    S.error = null;
    if (S.section === "bugs") await loadBugs();
    render();
  } catch (err) {
    if (S.charId !== id) return;
    if (S.data) { S.error = `Couldn't refresh: ${err.message}`; render(); }
    else S.el.innerHTML = `<div class="review"><p class="err">Couldn't load this: ${esc(err.message)}</p><button data-refresh>Try again</button></div>`;
  }
}

async function loadBugs() {
  S.bugs = null;
  try { S.bugs = (await call("bugs")).bugs; } catch (err) { S.bugs = []; S.error = `Couldn't load the bug list: ${err.message}`; }
}

async function change(path, payload) {
  const id = S.charId;
  S.busy = true; S.error = null; render();
  try {
    await call(`${encodeURIComponent(id)}/${path}`, payload);
    if (S.charId !== id) return;
    S.form = null; S.busy = false;
    await load();
  } catch (err) {
    if (S.charId !== id) return;
    S.busy = false; S.error = err.message; render();
  }
}

function send() {
  const f = S.form;
  change("review", { kind: f.kind, key: f.key, verdict: f.verdict, reason: f.reason, comment: f.comment, better: f.better,
    ranking: f.moved ? f.rank.map((o) => o.key) : [], scope: f.scope, tag: f.scope === "tag" ? f.tag : null, also_existing: f.also });
}

function wire(el) {
  if (el.dataset.reviewWired) return;
  el.dataset.reviewWired = "1";
  el.addEventListener("click", async (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    const d = b.dataset;
    if (d.sec) {
      S.section = d.sec; S.form = null; S.error = null;
      if (d.sec === "bugs") { S.bugs = null; render(); await loadBugs(); }
    }
    else if ("refresh" in d) return load();
    else if ("more" in d) { S.n = Math.min(400, S.n + 100); return load(); }
    else if (d.why) S.open.has(d.why) ? S.open.delete(d.why) : S.open.add(d.why);
    else if (d.yes) openForm(d.yes, "approve");
    else if (d.no) openForm(d.no, "disapprove");
    else if (d.reason) S.form.reason = S.form.reason === d.reason ? null : d.reason;
    else if (d.scope) S.form.scope = d.scope;
    else if (d.up || d.down) {
      const i = Number(d.up || d.down), j = d.up ? i - 1 : i + 1, r = S.form.rank;
      [r[i], r[j]] = [r[j], r[i]];
      S.form.moved = true;
    }
    else if ("cancel" in d) { S.form = null; S.error = null; }
    else if ("send" in d) return send();
    else if (d.undo) return change(`undo/${encodeURIComponent(d.undo)}`, {});
    render();
  });
  const keep = (e) => {
    const t = e.target;
    if ("debug" in t.dataset) { S.debug = t.checked; load(); return; }
    if (S.form && t.dataset.f) S.form[t.dataset.f] = t.type === "checkbox" ? t.checked : t.value;
  };
  el.addEventListener("input", keep);
}

export async function showReview(el, charId, force = false) {
  if (!el) return;
  ensureCss();
  wire(el);
  S.el = el;
  if (!charId) { el.innerHTML = '<p class="hint">Select a character.</p>'; return; }
  if (!force && S.charId === charId) return;               // as it is: what is being typed stays
  if (S.charId !== charId) Object.assign(S, { charId, data: null, form: null, open: new Set(), n: 60, error: null, busy: false });
  if (S.form) return;
  if (!S.data) el.innerHTML = '<p class="hint">Loading…</p>';
  await load();
}
