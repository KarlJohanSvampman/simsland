// src/beliefsTab.js -- the inspector's Beliefs tab: what they believe and how firmly, what they are on their way to
// believing, and what has moved it lately (backend: systems/conviction.py; the numbers in definitions.belief_rules).

const STYLE = `
.beliefs { font-size: 12px; line-height: 1.4; }
.beliefs h4 { margin: 12px 0 4px; font-size: 12px; text-transform: uppercase; letter-spacing: .05em; opacity: .75; }
.beliefs .hint { opacity: .6; font-size: 11px; margin: 0 0 6px; }
.beliefs .belief { padding: 6px 0; border-bottom: 1px solid rgba(255,255,255,.08); }
.beliefs .top { display: flex; justify-content: space-between; gap: 8px; }
.beliefs .top b { font-weight: 600; }
.beliefs .desc { opacity: .65; }
.beliefs .track { position: relative; height: 6px; margin: 5px 0 3px; border-radius: 3px; background: rgba(255,255,255,.1); }
.beliefs .fill { position: absolute; top: 0; bottom: 0; border-radius: 3px; }
.beliefs .mark { position: absolute; top: -2px; bottom: -2px; width: 1px; background: rgba(255,255,255,.55); }
.beliefs .log { font-size: 11px; opacity: .85; padding: 2px 0; }
.beliefs .pos { color: #3fb950; } .beliefs .neg { color: #f85149; }
`;

const RULES = { start: 0, candidate_start: -25, drop_below: -50, adopt_above: -1, fundamentalist_above: 50 };
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[ch]));
const at = (v) => (Math.max(-100, Math.min(100, v)) + 100) / 2;
const signed = (v) => `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(Math.round(v * 10) / 10)}`;

function bar(v, marks) {
  const color = v > 0 ? "#3fb950" : v < 0 ? "#d29922" : "transparent";
  return `<div class="track"><div class="fill" style="left:${Math.min(50, at(v))}%;width:${Math.abs(at(v) - 50)}%;background:${color}"></div>
    ${marks.map(([m, t]) => `<div class="mark" style="left:${at(m)}%" title="${esc(t)}"></div>`).join("")}</div>`;
}

export function renderBeliefs(el, c, ctx) {
  if (!el) return;
  if (!document.getElementById("beliefsTabCss")) {
    const st = document.createElement("style");
    st.id = "beliefsTabCss";
    st.textContent = STYLE;
    document.head.appendChild(st);
  }
  const defs = ctx.definitions || {}, r = { ...RULES, ...(defs.belief_rules || {}) }, tmpl = defs.belief_templates || {};
  const name = (b) => tmpl[b]?.name || b;
  const row = (b, v, note, marks) => `<div class="belief"><div class="top"><b>${esc(name(b))}</b><span>${signed(v)}</span></div>
    ${bar(v, marks)}<div>${esc(note)}</div><div class="desc">${esc(ctx.describe(tmpl[b]) || "")}</div></div>`;
  const word = (v) => v > r.fundamentalist_above ? "Fundamentalist believer" : v > 15 ? "Firm believer" : v >= -15 ? "Believes it"
    : v >= r.drop_below ? "Wavering" : "About to let go: may drop it any day";
  const held = (c.held_beliefs || []).map((b) => [b, c.conviction?.[b] ?? r.start]).sort((x, y) => y[1] - x[1]);
  const cands = Object.entries(c.belief_candidates || {}).map(([b, d]) => [b, d.conviction]).sort((x, y) => y[1] - x[1]);
  const log = (c.conviction_log || []).slice(-12).reverse();
  el.innerHTML = `<div class="beliefs"><h4>What they believe</h4>
    <p class="hint">Conviction, −100 to 100. The lines mark where they may drop it (${r.drop_below}) and where they turn fundamentalist (${r.fundamentalist_above}).</p>
    ${held.map(([b, v]) => row(b, v, word(v), [[r.drop_below, "may drop it"], [r.fundamentalist_above, "fundamentalist"]])).join("") || "Nothing in particular."}
    <h4>Might come to believe</h4>
    <p class="hint">Picked up from others. Above ${r.adopt_above} it may become theirs any day.</p>
    ${cands.map(([b, v]) => row(b, v, v > r.adopt_above ? "Close to believing it" : "Has come across it", [[r.adopt_above, "may adopt it"]])).join("") || "Nothing yet."}
    <h4>Lately</h4>${log.map((x) => `<div class="log">${esc(ctx.when(x.tick))} · ${esc(name(x.belief))} ${x.by ? `<span class="${x.by > 0 ? "pos" : "neg"}">${signed(x.by)}</span>` : ""} · ${esc(x.why)}</div>`).join("") || "Nothing has moved it yet."}</div>`;
}
