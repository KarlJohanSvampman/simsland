// src/reviewTab.js -- the inspector's Review tab: what is in a character's mind, why it's there, and your verdict on it
// (backend: systems/mind_review.py, api/mind_review.py).
//
//   Intentions   what they want to do, strongest first
//   Topics       what they want to talk about, and with whom
//   Memories     newest first (event-log entries left out unless asked for)
//   Conversations  every line can be put another way or taken out (teaches whoever said it); a whole conversation can be
//                made never to have happened, with a reason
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
.review .line { display: flex; gap: 6px; align-items: flex-start; padding: 5px 0; }
.review .line .label { flex: 1; min-width: 0; overflow-wrap: anywhere; }
.review .line b { font-weight: 600; }
.review .teach { display: flex; gap: 6px; align-items: center; opacity: 1; margin: 0; }
`;

const RANKED = 8;
const SECTIONS = [["intentions", "Intentions"], ["topics", "Topics"], ["memories", "Memories"], ["conversations", "Conversations"], ["verdicts", "Verdicts"], ["bugs", "Bugs"]];
const KIND = { intentions: "intention", topics: "topic", memories: "memory" };
const EMPTY = { intentions: "They want nothing in particular right now.", topics: "There's no one they want to talk to about anything right now.",
  memories: "No memories to show." };

const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[ch]));
const when = (tick) => (tick != null && window._simDateTimeAt ? window._simDateTimeAt(tick) : "");

let S = { charId: null, el: null, data: null, bugs: null, convs: null, nConvs: 20, section: "intentions", open: new Set(), form: null, error: null, busy: false, debug: false, n: 60 };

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
  S.form = { kind, key, verdict, reason: null, comment: "", better: "", rank: shown, moved: false, all: false, when: "circumstances", circ: [], condition: "", ways: [], scope: "similar", tag: item.tags?.[0] || "", also: false };
  S.error = null;
}

// Who learns from it: this sim, unless you tick it (for a whole conversation it starts ticked). A bug teaches nobody.
function teachBox() {
  const f = S.form;
  if (f.reason === "broken_logic") return "";
  return `<div><label class="teach"><input type="checkbox" data-f="all" data-redraw ${f.all ? "checked" : ""}> Teach all sims</label>
    <p class="hint">${f.all ? "Counts for every sim." : `Only ${esc(f.who || S.data.name)} learns from it.`}</p></div>`;
}

// A need that can be met in several ways: it stays, and so does the intention -- only some ways don't count for them.
function waysBox(item) {
  const f = S.form;
  return `<div><label>What shouldn't be a way to meet this need (${esc(item.need.name)})?</label><div class="row">${item.need.ways.map((w) =>
    `<button data-way="${esc(w.id)}" class="${f.ways.includes(w.id) ? "on" : ""}" aria-pressed="${f.ways.includes(w.id)}" ${w.out ? "disabled" : ""}>${esc(w.label)}${w.out ? " (excluded)" : ""}</button>`).join("")}</div>
    <p class="hint">${f.ways.length ? "The need stays, and they look for another way. They can still do this for other reasons." : "Choose none to remove the intention this once. The need stays, so it may come back."}</p></div>`;
}

// When isn't it wanted? Nothing runs out by itself.
function whenBox(item) {
  const f = S.form;
  if (item.need && !f.ways.length) return "";
  if (item.comes_back && !f.ways.length) return '<p class="hint">This is a real need, so it comes back while it lasts. What you write is still told to them.</p>';
  const picks = S.data.circumstances.map((o) => `<button data-circ="${esc(o.id)}" class="${f.circ.includes(o.id) ? "on" : ""}" aria-pressed="${f.circ.includes(o.id)}">${esc(o.label)}${o.now ? ' <span class="sub">(now)</span>' : ""}</button>`).join("");
  const ways = f.ways.length > 0;
  return `<div><label>${ways ? "When doesn't it count?" : "When shouldn't they?"}</label><div class="row">
    ${(ways ? [["never", "Always"], ["circumstances", "Only in certain circumstances"]] : [["circumstances", "In certain circumstances"], ["never", "Never"]]).map(([id, t]) => `<button data-when="${id}" class="${f.when === id ? "on" : ""}" aria-pressed="${f.when === id}">${t}</button>`).join("")}</div>
    ${f.when === "never" ? '<p class="hint">Until you undo it.</p>' : `<div class="row" style="margin-top:8px">${picks}</div>
      <p class="hint">${!f.circ.length && ways ? "Choose at least one." : f.circ.length ? "Whenever this is so. Of the same sort, any one is enough; different sorts must all be true." : "Nothing chosen: it's removed this once, and may come back."}</p>
      <input type="text" data-f="condition" aria-label="Other circumstances, in your own words" placeholder="or in your own words: when they just argued" value="${esc(f.condition)}">
      <p class="hint">Your own words are told to them, but the sim can't check them.</p>`}</div>`;
}

const sendRow = (text, off = false) => `<div class="row"><button class="go" data-send ${S.busy || off ? "disabled" : ""}>${text}</button>
    <button data-cancel>Cancel</button><span class="err" role="alert">${esc(S.error || "")}</span></div>`;

const reasonRow = (label) => `<div><label>${label}</label><div class="row">${Object.entries(S.data.reasons).map(([id, t]) =>
    `<button data-reason="${id}" class="${S.form.reason === id ? "on" : ""}" aria-pressed="${S.form.reason === id}">${esc(t)}</button>`).join("")}</div>
    ${S.form.reason === "broken_logic" ? '<p class="hint">Goes on the bug list. No sim learns anything from it.</p>' : ""}</div>`;

function form(item) {
  const f = S.form, no = f.verdict === "disapprove";
  const part = [];
  if (no) part.push(reasonRow("What's wrong with it?"));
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
  if (no && item.need && f.reason !== "broken_logic") part.push(waysBox(item));
  if (no && f.kind !== "memory" && f.reason !== "broken_logic") part.push(whenBox(item));
  part.push(teachBox(), sendRow(!no ? "Approve" : f.ways.length && f.reason !== "broken_logic" ? "Exclude from this need" : "Remove it"));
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

// ── conversations ──
const MEDIUM = { in_person: "in person", call: "call", text: "text", email: "email" };
const lineKey = (conv, i) => `${conv.key}#${i}`;

function lineForm() {
  const f = S.form, take = f.act === "remove";
  return `<div class="form">${take ? "" : `<div><label for="rvBetter">What ${esc(f.who)} says instead</label>
      <textarea id="rvBetter" data-f="better" rows="2">${esc(f.better)}</textarea></div>`}
    <div><label for="rvComment">Why? (optional)</label><input id="rvComment" type="text" data-f="comment" value="${esc(f.comment)}"></div>
    <p class="hint">Only ${esc(f.who)} learns from this${take ? "" : ", including the way it's put"}.</p>${sendRow(take ? "Remove the line" : "Replace the line")}</div>`;
}

function convForm() {
  return `<div class="form"><div><label for="rvComment">Why shouldn't it have happened? (required)</label>
      <textarea id="rvComment" data-f="comment" data-need rows="2">${esc(S.form.comment)}</textarea></div>
    ${reasonRow("Kind of problem (optional)")}
    <label class="teach"><input type="checkbox" data-f="never" ${S.form.never ? "checked" : ""}> Never bring this up again</label>${teachBox()}
    <p class="hint">It goes from everyone's log and memory. What it did to their feelings, and anything agreed in it, stays.</p>
    ${sendRow("Remove the conversation", !S.form.comment.trim())}</div>`;
}

function convHtml(x) {
  const open = S.open.has(x.key), why = S.open.has(`why:${x.key}`), f = S.form;
  const lines = open ? x.lines.map((l, i) => {
    const k = lineKey(x, i);
    return `<div class="line"><div class="label"><b>${esc(l.name.split(" ")[0])}:</b> ${esc(l.utterance)}</div>
      <button data-edit="${esc(k)}" aria-label="Replace this line" title="Replace">✎</button>
      <button data-cut="${esc(k)}" aria-label="Remove this line" title="Remove">✕</button></div>${f?.kind === "line" && f.key === k ? lineForm() : ""}`;
  }).join("") : "";
  return `<div class="item"><div class="top"><div class="label">With ${esc(x.with.join(" and ") || "someone")}${x.subject ? `: ${esc(x.subject)}` : ""}
      <div class="sub">${[x.active ? "going on now" : when(x.tick), MEDIUM[x.medium] || x.medium, `${esc(x.started_by.split(" ")[0])} started it`].filter(Boolean).join(" · ")}</div></div>
    <button data-open="${esc(x.key)}" aria-expanded="${open}">${open ? "Close" : `${x.lines.length} line${x.lines.length === 1 ? "" : "s"}`}</button>
    <button data-why="why:${esc(x.key)}" aria-expanded="${why}">Why</button>
    <button data-void="${esc(x.key)}" aria-label="Remove the whole conversation" title="Remove the whole conversation">👎</button></div>
    ${why ? whyRows(x.why) : ""}${f?.kind === "conversation" && f.key === x.key ? convForm() : ""}${lines}</div>`;
}

function openLine(k, act) {
  const [key, i] = k.split("#"), conv = S.convs.find((x) => x.key === key), l = conv?.lines[Number(i)];
  if (l) S.form = { kind: "line", act, key: k, conv: key, line: l, who: l.name, better: act === "edit" ? l.utterance : "", comment: "" };
  S.error = null;
}

async function loadConvs() {
  const id = S.charId;
  try {
    const got = (await call(`${encodeURIComponent(id)}/conversations?limit=${S.nConvs}`)).conversations;
    if (S.charId === id) S.convs = got;
  } catch (err) { if (S.charId === id) { S.convs = []; S.error = `Couldn't load the conversations: ${err.message}`; } }
}

function verdictHtml(r, whose = "") {
  const yes = r.verdict === "approve";
  const bits = [r.ways ? `Not by: ${r.ways.join(", ")}` : "", r.reason ? S.data.reasons[r.reason] : "", r.when === "never" ? (r.ways ? "" : "Never") : [r.not_when, r.condition].some(Boolean) ? `Not when ${[r.not_when, r.condition].filter(Boolean).join(", and ")}` : "", r.comment, r.better ? `${r.kind === "line" ? "Now" : "Better"}: ${r.better}` : "",
    r.ranking?.length > 1 ? `Preferred order: ${r.ranking.join(" › ")}` : ""].filter(Boolean);
  const open = S.open.has(r.id);
  return `<div class="item ${r.undone ? "undone" : ""}"><div class="top"><div class="label"><span class="${yes ? "good" : "bad"}">${yes ? "Approved" : r.kind === "line" && r.better ? "Replaced" : r.ways ? "Limited" : "Removed"}</span>
    ${esc(whose)}${r.kind === "line" ? `line by ${esc(r.speaker_name)}` : esc(r.kind)}: ${esc(r.label)}${bits.length ? `<div>${bits.map(esc).join("<br>")}</div>` : ""}<div class="sub">${[esc(when(r.tick)), r.all ? "taught all sims" : "", r.undone ? "undone" : ""].filter(Boolean).join(" · ")}</div></div>
    <button data-why="${esc(r.id)}" aria-expanded="${open}">Why</button>
    ${whose || r.undone ? "" : `<button data-undo="${esc(r.id)}" ${S.busy ? "disabled" : ""}>Undo</button>`}</div>${open ? whyRows(r.why) : ""}</div>`;
}

function verdicts() {
  const d = S.data;
  const held = d.blocks.map((b) => `<div class="item"><div class="top"><div class="label">${b.scope === "tag" ? `memories tagged ${esc(b.tag)}` : b.scope === "similar" ? "memories like" : b.kind === "way" ? "not counted" : esc(b.kind)}: ${esc(b.label)}
    <div class="sub">${b.kind === "way" ? (b.not_when ? `when ${esc(b.not_when)} · ` : "always · ") : b.not_when ? `when ${esc(b.not_when)} · ` : b.kind === "memory" ? "" : "never · "}${b.all ? "for all sims · " : ""}${b.kind === "way" ? "until you undo it" : b.hits ? `kept away ${b.hits} time${b.hits === 1 ? "" : "s"}` : "hasn't come up again"}</div></div>
    <button data-undo="${esc(b.review_id)}" ${S.busy ? "disabled" : ""}>Allow again</button></div></div>`).join("");
  const taught = (d.lessons || []).map((x) => `<div class="item"><div class="top"><div class="label">${esc(x.text)}<div class="sub">${x.all ? "all sims" : `only ${esc(d.name)}`}${x.from && x.all ? ` · from ${esc(x.from)}` : ""}</div></div>
    <button data-undo="${esc(x.review_id)}" ${S.busy ? "disabled" : ""}>Undo</button></div></div>`).join("");
  return `<h4>Guidelines</h4>${taught || '<p class="hint">None yet. They come from the reasons you give.</p>'}
    <h4>Being kept away</h4>${held || '<p class="hint">Nothing.</p>'}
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
  if (S.section === "conversations") {
    if (!S.convs) return '<p class="hint">Loading…</p>';
    return (S.convs.map(convHtml).join("") || '<p class="hint">No conversations kept.</p>')
      + (S.convs.length >= S.nConvs && S.nConvs < 90 ? '<p><button data-more>Show more</button></p>' : "");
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
    if (S.section === "conversations") await loadConvs(); else S.convs = null;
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
  if (f.kind === "line") {
    if (f.act === "edit" && !f.better.trim()) { S.error = "Write what they say instead, or cancel and remove the line."; return render(); }
    return change("line", { conv_id: f.conv, tick: f.line.tick, speaker: f.line.speaker, utterance: f.line.utterance,
      better: f.act === "edit" ? f.better : "", comment: f.comment });
  }
  if (f.kind === "conversation") return change("conversation", { conv_id: f.key, comment: f.comment, reason: f.reason, teach_all: f.all, never: f.never });
  const bug = f.reason === "broken_logic";
  change("review", { teach_all: f.all, when: f.when, circumstances: bug ? [] : f.circ, ways: bug ? [] : f.ways, condition: f.condition, kind: f.kind, key: f.key, verdict: f.verdict, reason: f.reason, comment: f.comment, better: f.better,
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
      if (d.sec === "conversations") { S.convs = null; render(); await loadConvs(); }
    }
    else if ("refresh" in d) return load();
    else if ("more" in d && S.section === "conversations") { S.nConvs = Math.min(90, S.nConvs + 20); await loadConvs(); }
    else if ("more" in d) { S.n = Math.min(400, S.n + 100); return load(); }
    else if (d.why) S.open.has(d.why) ? S.open.delete(d.why) : S.open.add(d.why);
    else if (d.open) S.open.has(d.open) ? S.open.delete(d.open) : S.open.add(d.open);
    else if (d.edit) openLine(d.edit, "edit");
    else if (d.cut) openLine(d.cut, "remove");
    else if (d.void) { S.form = { kind: "conversation", verdict: "disapprove", key: d.void, comment: "", reason: null, all: true, never: false,
      who: S.convs.find((x) => x.key === d.void)?.started_by }; S.error = null; }
    else if (d.yes) openForm(d.yes, "approve");
    else if (d.no) openForm(d.no, "disapprove");
    else if (d.reason) S.form.reason = S.form.reason === d.reason ? null : d.reason;
    else if (d.way) {
      const had = S.form.ways.length;
      S.form.ways = S.form.ways.includes(d.way) ? S.form.ways.filter((x) => x !== d.way) : [...S.form.ways, d.way];
      if (!had) S.form.when = "never";
      if (!S.form.ways.length) { S.form.when = "circumstances"; S.form.circ = []; }
    }
    else if (d.when) S.form.when = d.when;
    else if (d.circ) S.form.circ = S.form.circ.includes(d.circ) ? S.form.circ.filter((x) => x !== d.circ) : [...S.form.circ, d.circ];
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
    if (S.form && "redraw" in t.dataset) render();
    if (S.form && "need" in t.dataset) { const b = S.el.querySelector("[data-send]"); if (b) b.disabled = S.busy || !t.value.trim(); }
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
  if (S.charId !== charId) Object.assign(S, { charId, data: null, form: null, open: new Set(), n: 60, convs: null, nConvs: 20, error: null, busy: false });
  if (S.form) return;
  if (!S.data) el.innerHTML = '<p class="hint">Loading…</p>';
  await load();
}
