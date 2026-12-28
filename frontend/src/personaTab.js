// src/personaTab.js -- the inspector's Persona tab: what a director sets by hand on a live character, and the record of
// how their personality has changed (backend: systems/personality_profile.py, api/persona.py).
//
//   traits                  their personality tags (editable; a change here is logged as "set by hand")
//   personality_traits      tags they picked up later from people around them (shown, changed by the sim)
//   speech_quirks           how they talk
//   insecurities            what they are insecure about
//   confidence_sources      what their self-confidence rests on
//   mood_traits             per mood: traits that show only while they are in it
//   trait_log               every change to either trait list: when, what, why
//
// Loaded when the tab opens or the selected character changes -- not on every world update, which would wipe what is
// being typed.

const STYLE = `
.persona { font-size: 12px; line-height: 1.4; }
.persona h4 { margin: 12px 0 4px; font-size: 12px; text-transform: uppercase; letter-spacing: .05em; opacity: .75; }
.persona .hint { opacity: .6; font-size: 11px; margin: 0 0 4px; }
.persona .chips { display: flex; flex-wrap: wrap; gap: 4px; align-items: center; min-height: 24px; }
.persona .chip { background: rgba(255,255,255,.1); border-radius: 999px; padding: 1px 4px 1px 9px; display: inline-flex; gap: 4px; align-items: center; }
.persona .chip.fixed { padding-right: 9px; opacity: .8; }
.persona .chip button { background: none; border: none; color: inherit; cursor: pointer; opacity: .6; padding: 0 3px; font-size: 13px; }
.persona .chip button:hover { opacity: 1; }
.persona input.add { background: transparent; border: 1px dashed rgba(255,255,255,.3); border-radius: 999px; color: inherit; padding: 2px 9px; width: 100%; max-width: 160px; box-sizing: border-box; font: inherit; }
.persona input.add:focus { outline: none; border-color: #58a6ff; }
.persona table { width: 100%; border-collapse: collapse; }
.persona td { padding: 4px 4px; border-bottom: 1px solid rgba(255,255,255,.08); vertical-align: top; }
.persona td.mood { white-space: nowrap; width: 1%; padding-right: 10px; }
.persona tr.now td.mood { color: #58a6ff; font-weight: 600; }
.persona .pos { color: #3fb950; } .persona .neg { color: #f85149; }
.persona .bar { display: flex; gap: 8px; align-items: center; margin: 0 0 4px; position: sticky; top: 0; padding: 6px 0; z-index: 2;
  background: var(--panel-bg, rgba(16,18,24,.97)); }
.persona .moodrow { padding: 5px 0; border-bottom: 1px solid rgba(255,255,255,.08); }
.persona .moodrow.now .name { color: #58a6ff; font-weight: 600; }
.persona .moodrow .name { margin-bottom: 3px; }
.persona .bar button { background: #1f6feb; color: #fff; border: none; border-radius: 6px; padding: 4px 12px; cursor: pointer; font: inherit; }
.persona .bar button:disabled { opacity: .45; cursor: default; }
.persona .bar .msg { opacity: .7; }
.persona .log td { font-size: 11px; }
.persona textarea { width: 100%; box-sizing: border-box; font: inherit; line-height: 1.5; color: inherit; background: rgba(0,0,0,.3); border: 1px solid rgba(255,255,255,.2); border-radius: 6px; padding: 7px 8px; }
.persona .btns { display: flex; flex-wrap: wrap; gap: 5px; margin-top: 5px; align-items: center; }
.persona .btns button { background: rgba(255,255,255,.08); color: inherit; border: 1px solid rgba(255,255,255,.14); border-radius: 6px; padding: 4px 9px; cursor: pointer; font: inherit; }
.persona .btns button:disabled { opacity: .45; cursor: default; }
.persona .means { margin: 6px 0 0; font-size: 11px; opacity: .85; }
.persona .means div { margin-bottom: 4px; }
.persona .means input { width: 100%; box-sizing: border-box; background: rgba(0,0,0,.3); color: inherit; border: 1px solid rgba(255,255,255,.2); border-radius: 6px; padding: 4px 6px; font: inherit; }
`;

const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[ch]));

let state = { charId: null, data: null, dirty: false, el: null };

function ensureCss() {
  if (document.getElementById("personaTabCss")) return;
  const st = document.createElement("style");
  st.id = "personaTabCss";
  st.textContent = STYLE;
  document.head.appendChild(st);
}

const TRAIT_KEYS = (key) => key === "traits" || key === "personality_traits" || key.startsWith("mood:");

function chipEditor(key, tags, placeholder) {
  const info = TRAIT_KEYS(key) ? state.data?.trait_info || {} : {};
  const chips = (tags || []).map((t, i) =>
    `<span class="chip" title="${esc(state.data?.trait_notes?.[t] || info[t]?.description || "")}">${esc(t)}<button data-del="${esc(key)}" data-i="${i}" title="Remove">×</button></span>`).join("");
  return `<div class="chips">${chips}<input class="add" data-add="${esc(key)}" ${TRAIT_KEYS(key) ? 'list="personaTraits"' : ""} placeholder="${esc(placeholder)}"></div>`;
}

// What each trait means: what the simulation knows, or -- for one of your own making -- a line you write.
function meanings(d) {
  const info = d.trait_info || {};
  return `<details class="means" ${state.meansOpen ? "open" : ""} data-means><summary>What these mean</summary>${[...new Set([...d.traits, ...(d.personality_traits || [])])].map((t) =>
    info[t]?.description ? `<div><b>${esc(info[t].name)}</b>: ${esc(info[t].description)}</div>`
      : `<div><b>${esc(t)}</b><input data-note="${esc(t)}" value="${esc(d.trait_notes?.[t])}" placeholder="describe it: &quot;Comes alive after midnight.&quot;" aria-label="What ${esc(t)} means"></div>`).join("")}</details>`;
}

function summaryHtml(d) {
  const s = d.summary || {};
  const changed = [...(s.added || []).map((t) => `+${t}`), ...(s.removed || []).map((t) => `−${t}`)];
  return `<h4>Who they are</h4>
    <p class="hint">${s.saved ? "This is part of what they are told about themselves." : "Put together from their traits. Save it and it becomes part of what they are told about themselves."}
      ${changed.length ? `<br>Their traits have changed since it was written: ${esc(changed.join(", "))}.` : ""}</p>
    <textarea data-summary rows="9" aria-label="Who they are">${esc(state.summary)}</textarea>
    <div class="btns"><button data-compile>Rebuild from traits</button><button data-prose ${state.writing ? "disabled" : ""}>${state.writing ? "Writing…" : "Write it as prose (AI)"}</button>
      ${s.saved ? "" : `<button data-use>${state.useSummary ? "Will be saved ✓" : "Use this"}</button>`}
      <span class="neg" role="alert">${esc(state.proseError || "")}</span></div>`;
}

function get(key) {
  const d = state.data;
  if (key.startsWith("mood:")) return (d.mood_traits[key.slice(5)] ||= []);
  return (d[key] ||= []);
}

function render() {
  const d = state.data, el = state.el;
  if (!el || !d) return;
  const logRows = (d.trait_log || []).slice().reverse().map((e) => `
    <tr><td style="white-space:nowrap">${esc(e.when || (window._simDateTimeAt ? window._simDateTimeAt(e.tick) : ""))}</td>
        <td>${(e.added || []).map((t) => `<span class="pos">+${esc(t)}</span>`).join(" ")}
            ${(e.removed || []).map((t) => `<span class="neg">−${esc(t)}</span>`).join(" ")}
            ${e.list === "personality_traits" ? '<span class="hint">(picked up)</span>' : ""}</td>
        <td>${esc(e.why)}</td></tr>`).join("");
  el.innerHTML = `<div class="persona">
    <div class="bar"><button data-save ${state.dirty ? "" : "disabled"}>Save</button>
      <span class="msg">${state.dirty ? "unsaved changes" : ""}</span></div>

    ${(d.llm_profiles || []).length > 1 || d.llm_profile ? `<h4>AI model</h4>
    <p class="hint">Which model this character thinks and talks with (backend/llm_profiles.json).
      Now using: <b>${esc(d.llm_profile_in_use || "")}</b></p>
    <select data-llm>
      <option value="" ${d.llm_profile ? "" : "selected"}>default (${esc(d.llm_profile_default || "")})</option>
      ${(d.llm_profiles || []).map((p) => `<option value="${esc(p.name)}" ${p.name === d.llm_profile ? "selected" : ""}>
        ${esc(p.name)} -- ${esc(p.label)} ${esc(p.model)}</option>`).join("")}
    </select>` : ""}

    ${summaryHtml(d)}

    <datalist id="personaTraits">${Object.entries(d.trait_info || {}).map(([id, t]) => `<option value="${esc(id)}">${esc(t.name)}</option>`).join("")}</datalist>
    <h4>Personality traits</h4>
    <p class="hint">Pick one from the list, or write your own and say what it means below.</p>
    ${chipEditor("traits", d.traits, "add a trait…")}
    <p class="hint" style="margin-top:6px">Picked up later from people around them (the simulation adds to these):</p>
    ${chipEditor("personality_traits", d.personality_traits, "add a trait…")}
    ${meanings(d)}

    <h4>Speech quirks</h4>
    <p class="hint">How they talk -- "says 'like' a lot", "never swears", "trails off mid-sentence".</p>
    ${chipEditor("speech_quirks", d.speech_quirks, "add a quirk…")}

    <h4>Skin colour</h4>
    <p class="hint">What others' beliefs can go by (the "has" of a belief's impressions in Definitions).</p>
    <select data-skin aria-label="Skin colour">${(d.skin_tones || []).map((t) => `<option ${t === d.skin_tone ? "selected" : ""}>${esc(t)}</option>`).join("")}</select>

    <h4>Insecurities</h4>
    <p class="hint">What they are insecure about.</p>
    ${chipEditor("insecurities", d.insecurities, "add an insecurity…")}

    <h4>Self-confidence rests on</h4>
    ${chipEditor("confidence_sources", d.confidence_sources, "add a source…")}

    <h4>What inspires them</h4>
    <p class="hint">Inspired right now: ${esc(d.inspiration?.level ?? "?")} of 100. The more inspired, the more they want to create something. Pick up to ${esc(d.inspiration?.most ?? 3)}.</p>
    <div class="btns">${Object.entries(d.inspiration?.all || {}).map(([id, t]) => {
      const on = d.inspiration.sources.includes(id);
      return `<button data-inspire="${esc(id)}" aria-pressed="${on}" ${on ? 'style="background:#1f6feb;color:#fff"' : ""} ${!on && d.inspiration.sources.length >= d.inspiration.most ? "disabled" : ""}>${esc(t)}</button>`;
    }).join("")}</div>

    <h4>Meters</h4>
    <p class="hint">These move with what they do (each activity in Definitions says how), with the impressions others leave on them, and with what happens to them. Their traits, and the needs that go unmet, decide how much of what is added counts.</p>
    ${(d.meters || []).map(meterRow).join("")}

    <h4>Impressions of others</h4>
    <p class="hint">Picked by the AI after each conversation, and for what they see and overhear, from impression_templates in Definitions.</p>
    ${(d.impressions || []).map(impressionRow).join("") || '<p class="hint">None yet.</p>'}

    <h4>Self-pity</h4>
    ${selfPity(d.self_pity)}

    <h4>State of mind</h4>
    <p class="hint">One at a time, looked at every hour: while theirs holds, only a more severe one can take over. While it lasts, it lends them the traits listed; add your own per state for this sim.</p>
    ${(d.states || []).filter((s) => s.in).map((s) => stateRow(s, d)).join("") || '<p class="hint">Neutral: in no particular state right now.</p>'}
    <details ${state.statesOpen ? "open" : ""} data-states><summary>All other states</summary>${(d.states || []).filter((s) => !s.in).map((s) => stateRow(s, d)).join("")}</details>

    <h4>Trait changes</h4>
    ${logRows ? `<table class="log">${logRows}</table>` : '<p class="hint">No changes recorded yet.</p>'}
  </div>`;
}

function impressionRow(p) {
  const often = p.often.map((o) => `${esc(o.name.toLowerCase())}${o.times > 1 ? ` ×${esc(o.times)}` : ""}`).join(", ");
  const log = p.log.map((e) => `<li><b>${esc(e.names.join(", "))}</b> · ${esc(e.of)}${e.why ? `: ${esc(e.why)}` : ""}${e.beliefs?.length ? ` <span class="hint">(belief: ${esc(e.beliefs.join(", "))})</span>` : ""}</li>`).join("");
  return `<div class="moodrow"><div class="name">${esc(p.name)}${often ? ` <span class="hint">lately ${often}</span>` : ""}</div>
    ${p.expects ? `<p class="hint">Expects: ${esc(p.expects)}</p>` : ""}<ul class="hint" style="margin:4px 0 0 16px;padding:0">${log}</ul></div>`;
}

function meterRow(m) {
  const list = (o, pre) => Object.entries(o || {}).map(([t, p]) => `${pre}${esc(t.replaceAll("_", " "))} ${esc(p)}%`);
  const pct = [...list(m.states, "state of mind: "), ...list(m.traits, ""), ...list(m.needs, "unmet need: ")].join(", ");
  const log = (m.log || []).map((e) => `${e.by > 0 ? "+" : ""}${esc(e.by)} ${esc(e.why)}`).join("; ");
  return `<div class="moodrow" title="${esc(m.description || "")}">
    <div class="name">${esc(m.name)}: ${esc(m.level)}${m.decay?.points ? ` <span class="hint">loses ${esc(m.decay.points)} every ${m.decay.hours === 1 ? "hour" : `${esc(m.decay.hours)} hours`}</span>` : ""}</div>
    <div style="height:6px;background:#30363d;border-radius:3px"><div style="height:6px;border-radius:3px;width:${Math.max(0, Math.min(100, Number(m.level) || 0))}%;background:${m.good ? "#3fb950" : "#d29922"}"></div></div>
    ${pct ? `<p class="hint">Counts ${esc(m.modifier)}% for them: ${pct}</p>` : ""}${log ? `<p class="hint">Lately: ${log}</p>` : ""}</div>`;
}

function stateRow(s, d) {
  const tone = s.polarity === "positive" ? "pos" : s.polarity === "negative" ? "neg" : "";
  const made = s.made_of.map((m) => `${esc(m.what)} ${m.points > 0 ? "+" : ""}${esc(m.points)}`).join(", ");
  return `<div class="moodrow ${s.in ? "now" : ""}">
    <div class="name"><span class="${tone}">●</span> ${esc(s.name)}${s.in ? " (now)" : ""} <span class="hint">severity ${esc(s.severity ?? 0)}</span></div>
    <p class="hint">${esc(s.description)} ${s.default ? "Their state when no other applies" : s.in ? `At ${esc(s.score)}, ends below ${esc(s.leave)}` : `At ${esc(s.score)}, starts at ${esc(s.enter)}`}${made ? `: ${made}` : ""}.</p>
    ${s.traits.length ? `<p class="hint">Lends them: ${esc(s.traits.map((t) => t.replaceAll("_", " ")).join(", "))}</p>` : ""}
    ${chipEditor("mood:" + s.id, (d.mood_traits || {})[s.id], "add a trait…")}</div>`;
}

function selfPity(p) {
  if (!p) return "";
  const nice = (l) => l.map((t) => esc(t.replaceAll("_", " "))).join(", ");
  const color = p.level >= p.deep ? "#d9534f" : p.level >= p.high ? "#e08e0b" : p.level >= p.low ? "#c9b037" : "#3fa45b";
  const how = p.prone >= 1.3 ? "Prone to it" : p.prone <= 0.8 ? "Not prone to it" : "About average";
  const why = [p.more.length ? `more: ${nice(p.more)}` : "", p.less.length ? `less: ${nice(p.less)}` : ""].filter(Boolean).join("; ");
  return `<div role="meter" aria-label="Self-pity" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${esc(p.level)}" style="background:#2a2f3a;border-radius:6px;height:10px"><div style="width:${Number(p.level)}%;background:${color};height:10px;border-radius:6px"></div></div>
    <p class="hint">${esc(p.level)} of 100. ${how} (×${esc(p.prone)}${why ? `; ${why}` : ""}). It follows from their traits: change those to change this.</p>
    ${p.shows ? `<p class="hint">What others see: ${esc(p.shows)}.</p>` : ""}
    ${p.therapist !== null ? `<p class="hint">Seeing a therapist in ${esc(p.therapist)} days.</p>` : ""}
    ${p.log.length ? `<table class="log">${p.log.map((e) => `<tr><td>${e.by > 0 ? "+" : ""}${esc(e.by)}</td><td>${esc(e.why)}</td><td>${esc(e.hours_ago)} h ago</td></tr>`).join("")}</table>` : '<p class="hint">Nothing has moved it yet.</p>'}`;
}

async function save() {
  const d = state.data;
  const body = { traits: d.traits, personality_traits: d.personality_traits, trait_notes: d.trait_notes, inspiration_sources: d.inspiration?.sources, speech_quirks: d.speech_quirks, insecurities: d.insecurities,
                 confidence_sources: d.confidence_sources, mood_traits: d.mood_traits,
                 llm_profile: d.llm_profile || "", skin_tone: d.skin_tone || "" };
  if (state.useSummary || d.summary?.saved) body.summary = state.summary;
  const msg = state.el.querySelector(".msg");
  if (msg) msg.textContent = "saving…";
  try {
    const r = await fetch(`/api/characters/${encodeURIComponent(state.charId)}/persona`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const out = await r.json();
    if (!out.ok) throw new Error(out.error || r.statusText);
    take(out);
    state.dirty = false;
    render();
  } catch (err) {
    if (msg) msg.textContent = `couldn't save: ${err.message}`;
  }
}

// The answer from the server, and the summary to show: the saved one, else the one compiled from their traits.
function take(out) {
  state.data = out;
  state.summary = out.summary?.text || out.summary?.compiled || "";
  state.useSummary = false;
}

function setDirty() {
  state.dirty = true;
  const b = state.el.querySelector("[data-save]"), m = state.el.querySelector(".bar .msg");
  if (b) b.disabled = false;
  if (m) m.textContent = "unsaved changes";
}

async function prose() {
  const id = state.charId;
  state.writing = true; state.proseError = ""; render();
  let out;
  try {
    const r = await fetch(`/api/characters/${encodeURIComponent(id)}/persona/prose`, { method: "POST" });
    out = await r.json();
  } catch (err) { out = { ok: false, error: err.message }; }
  if (state.charId !== id) return;
  state.writing = false;
  if (out.ok) { state.summary = out.text; state.useSummary = true; state.dirty = true; } else state.proseError = out.error || "It couldn't be written.";
  render();
}

function wire(el) {
  if (el.dataset.personaWired) return;
  el.dataset.personaWired = "1";
  el.addEventListener("click", (e) => {
    const del = e.target.closest("[data-del]");
    if (del) {
      get(del.dataset.del).splice(Number(del.dataset.i), 1);
      state.dirty = true;
      render();
      return;
    }
    if (e.target.closest("[data-save]")) save();
    if (e.target.closest("[data-prose]")) prose();
    const ins = e.target.closest("[data-inspire]");
    if (ins) {
      const s = state.data.inspiration, id = ins.dataset.inspire;
      s.sources = s.sources.includes(id) ? s.sources.filter((x) => x !== id) : [...s.sources, id];
      state.dirty = true;
      render();
    }
    if (e.target.closest("[data-compile]")) {
      state.summary = state.data.summary?.compiled || "";
      if (state.data.summary?.saved) state.dirty = true;
      render();
    }
    if (e.target.closest("[data-use]")) { state.useSummary = true; state.dirty = true; render(); }
  });
  el.addEventListener("toggle", (e) => { if (e.target.matches?.("[data-means]")) state.meansOpen = e.target.open; if (e.target.matches?.("[data-states]")) state.statesOpen = e.target.open; }, true);
  el.addEventListener("input", (e) => {
    const t = e.target;
    if ("summary" in t.dataset) { state.summary = t.value; state.useSummary = true; setDirty(); const u = el.querySelector("[data-use]"); if (u) u.textContent = "Will be saved ✓"; }
    if (t.dataset.note) { (state.data.trait_notes ||= {})[t.dataset.note] = t.value; setDirty(); }
  });
  el.addEventListener("change", (e) => {
    const skin = e.target.closest("select[data-skin]");
    if (skin) {
      state.data.skin_tone = skin.value;
      state.dirty = true;
      render();
      return;
    }
    const sel = e.target.closest("select[data-llm]");
    if (!sel) return;
    state.data.llm_profile = sel.value || null;
    state.dirty = true;
    render();
  });
  el.addEventListener("keydown", (e) => {
    const inp = e.target.closest("input[data-add]");
    if (!inp || e.key !== "Enter") return;
    let v = inp.value.trim();
    if (!v) return;
    if (TRAIT_KEYS(inp.dataset.add)) {                   // "Low Self-Control" -> the trait it names
      const plain = (x) => String(x).toLowerCase().replace(/[^a-z0-9]+/g, "");
    const known = Object.entries(state.data.trait_info || {}).find(([id, t]) => [plain(id), plain(t.name)].includes(plain(v)));
      if (known) v = known[0]; else state.meansOpen = true;
    }
    const list = get(inp.dataset.add);
    if (!list.includes(v)) list.push(v);
    state.dirty = true;
    const key = inp.dataset.add;
    render();
    state.el.querySelector(`input[data-add="${window.CSS?.escape ? window.CSS.escape(key) : key}"]`)?.focus();
  });
}

// Show charId's persona in el. Re-fetches only for a different character (or force), so typing isn't wiped.
export async function showPersona(el, charId, force = false) {
  if (!el) return;
  ensureCss();
  wire(el);
  state.el = el;
  if (!charId) { el.innerHTML = '<p class="hint">Select a character.</p>'; return; }
  if (!force && state.charId === charId && state.data) { if (!el.firstChild) render(); return; }   // left as it is: a redraw takes the cursor out of what is being typed
  if (state.dirty && state.charId && state.charId !== charId &&
      !confirm("Leave this character's persona without saving?")) return;
  state = { charId, data: null, dirty: false, el };
  el.innerHTML = '<p class="hint">Loading…</p>';
  try {
    const r = await fetch(`/api/characters/${encodeURIComponent(charId)}/persona`);
    const out = await r.json();
    if (state.charId !== charId) return;                 // another character was selected meanwhile
    if (!out.ok) throw new Error(out.error || r.statusText);
    out.mood_traits ||= {};
    take(out);
    render();
  } catch (err) {
    el.innerHTML = `<p class="hint">Couldn't load the persona: ${esc(err.message)}</p>`;
  }
}
